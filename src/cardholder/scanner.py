# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera barcode scanner.

Camera access goes through the xdg-desktop-portal Camera interface (PipeWire),
which is what works inside Flatpak and on Phosh/postmarketOS: PipeWire on the
host reads the sensor with its libcamera plugin. Among the PipeWire camera
nodes we prefer the libcamera ones (back camera first), because phones often
expose the same sensor as V4L2 nodes that don't work. Outside a sandbox we fall
back to libcamerasrc if the portal is unavailable. Camera discovery follows
Paperlight (https://github.com/woidboy/paperlight).
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from gettext import gettext as _

import gi
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import barcodes

try:
    gi.require_version("Gst", "1.0")
    gi.require_version("GstVideo", "1.0")
    from gi.repository import Gst, GstVideo
    Gst.init(None)
except (ValueError, ImportError):
    Gst = None

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
CAMERA_IFACE = "org.freedesktop.portal.Camera"
IN_FLATPAK = os.path.exists("/.flatpak-info")
DISCOVERY_TIMEOUT = 6.0  # seconds to wait for PipeWire to list the cameras


def _props(device) -> dict:
    props = device.get_properties()
    out = {}
    if props is not None:
        for i in range(props.n_fields()):
            key = props.nth_field_name(i)
            try:
                out[key] = props.get_value(key)
            except TypeError:
                pass
    return out


def _is_libcamera(props: dict) -> bool:
    return (props.get("device.api") == "libcamera"
            or str(props.get("object.path", "")).startswith("libcamera")
            or any(k.startswith("api.libcamera") for k in props))


def _back_first(props: dict) -> int:
    location = str(props.get("api.libcamera.location", "")).lower()
    return {"back": 0, "1": 0, "front": 1, "0": 1}.get(location, 2)


def list_pipewire_cameras(fd: int):
    """Camera devices on the portal's PipeWire connection, best first.

    Returns None if GStreamer's PipeWire device provider is missing.
    """
    factory = Gst.DeviceProviderFactory.find("pipewiredeviceprovider")
    if factory is None:
        return None
    provider = factory.get()
    if provider.find_property("fd"):
        provider.set_property("fd", os.dup(fd))
    found = []
    if provider.start():
        found = [d for d in provider.get_devices() if d.has_classes("Video/Source")]
        provider.stop()
    cams = [(d, _props(d)) for d in found]
    cams = [c for c in cams if _is_libcamera(c[1])] or cams
    cams.sort(key=lambda c: _back_first(c[1]))
    return [d for d, _p in cams]


def camera_supported() -> bool:
    return Gst is not None and barcodes.available() and Gst.ElementFactory.find("appsink") is not None


def _sink_caps() -> str:
    return ("videoconvert ! videoscale ! video/x-raw,format=RGBA,width=[16,1280],height=[16,1280],"
            "pixel-aspect-ratio=1/1 ! appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false")


class PortalCamera:
    """Asks the portal for camera access and returns a PipeWire fd via callback(fd | None, error)."""

    def __init__(self, callback):
        self.callback = callback
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self._sub = None

    def start(self):
        try:
            present = self.bus.call_sync(PORTAL_BUS, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get",
                                         GLib.Variant("(ss)", (CAMERA_IFACE, "IsCameraPresent")),
                                         GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None)
            if not present.unpack()[0]:
                self.callback(None, _("No camera was found"))
                return
        except GLib.Error as e:
            self.callback(None, e.message)
            return
        token = "cardholder_" + secrets.token_hex(6)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        handle = f"{PORTAL_PATH}/request/{sender}/{token}"
        self._sub = self.bus.signal_subscribe(PORTAL_BUS, "org.freedesktop.portal.Request", "Response",
                                              handle, None, Gio.DBusSignalFlags.NO_MATCH_RULE,
                                              self._on_response)
        self.bus.call(PORTAL_BUS, PORTAL_PATH, CAMERA_IFACE, "AccessCamera",
                      GLib.Variant("(a{sv})", ({"handle_token": GLib.Variant("s", token)},)),
                      GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, -1, None, self._on_called)

    def _on_called(self, bus, res):
        try:
            bus.call_finish(res)
        except GLib.Error as e:
            self._unsubscribe()
            self.callback(None, e.message)

    def _unsubscribe(self):
        if self._sub is not None:
            self.bus.signal_unsubscribe(self._sub)
            self._sub = None

    def _on_response(self, _conn, _sender, _path, _iface, _signal, params):
        self._unsubscribe()
        code, _results = params.unpack()
        if code != 0:
            self.callback(None, _("Camera access was denied"))
            return
        try:
            ret, fds = self.bus.call_with_unix_fd_list_sync(
                PORTAL_BUS, PORTAL_PATH, CAMERA_IFACE, "OpenPipeWireRemote",
                GLib.Variant("(a{sv})", ({},)), GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE,
                -1, None, None)
            fd = fds.get(ret.unpack()[0])
        except GLib.Error as e:
            self.callback(None, e.message)
            return
        self.callback(fd, None)


class ScannerPage(Adw.NavigationPage):
    def __init__(self, win, on_result):
        super().__init__(title=_("Scan Barcode"))
        self.win = win
        self.on_result = on_result
        self.pipeline = None
        self.fd = None
        self._busy = False
        self._last_decode = 0.0
        self._done = False
        self._deadline = 0.0

        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, hexpand=True, vexpand=True)
        self.picture.add_css_class("camera-preview")
        guide = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        guide.set_size_request(260, 180)
        guide.add_css_class("scan-guide")
        hint = Gtk.Label(label=_("Point the camera at the barcode"), valign=Gtk.Align.END,
                         margin_bottom=24, wrap=True, justify=Gtk.Justification.CENTER)
        hint.add_css_class("osd")
        hint.add_css_class("scan-hint")
        overlay = Gtk.Overlay(child=self.picture)
        overlay.add_overlay(guide)
        overlay.add_overlay(hint)

        self.spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32,
                                   halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        image_btn = Gtk.Button(label=_("Scan from _Image…"), use_underline=True, halign=Gtk.Align.CENTER)
        image_btn.add_css_class("pill")
        image_btn.connect("clicked", self._fallback_image)
        self.error_page = Adw.StatusPage(icon_name="camera-disabled-symbolic",
                                         title=_("Camera Unavailable"), child=image_btn)

        self.stack = Gtk.Stack()
        self.stack.add_named(self.spinner, "wait")
        self.stack.add_named(overlay, "camera")
        self.stack.add_named(self.error_page, "error")

        tv = Adw.ToolbarView(content=self.stack)
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        self.connect("shown", lambda *_a: self._start())
        self.connect("hidden", lambda *_a: self._stop())

    # -------------------------------------------------------------------
    def _start(self):
        if not camera_supported():
            self._error(_("GStreamer or zxing-cpp is missing"))
            return
        try:
            PortalCamera(self._on_portal).start()
        except GLib.Error as e:
            self._on_portal(None, e.message)

    def _on_portal(self, fd, error):
        if fd is not None:
            self.fd = fd
            self._deadline = time.monotonic() + DISCOVERY_TIMEOUT
            self._poll_pipewire()
            return
        if not IN_FLATPAK and Gst.ElementFactory.find("libcamerasrc"):
            if self._launch(Gst.ElementFactory.make("libcamerasrc", None)):
                return
        self._error(error or _("No camera was found"))

    def _poll_pipewire(self):
        """PipeWire lists its nodes shortly after connecting, so retry for a few seconds."""
        if self.fd is None or self._done:
            return False
        devices = list_pipewire_cameras(self.fd)
        if devices is None:  # no device provider: let pipewiresrc pick the default node
            src = Gst.ElementFactory.make("pipewiresrc", None)
            if src is None:
                self._error(_("GStreamer's PipeWire plugin is missing"))
                return False
            src.set_property("fd", os.dup(self.fd))
            self._launch(src)
            return False
        if devices:
            src = devices[0].create_element(None)
            if src is not None and src.find_property("fd"):
                src.set_property("fd", os.dup(self.fd))  # each consumer closes its own copy
            if src is None or not self._launch(src):
                self._error(_("The camera couldn't be started"))
            return False
        if time.monotonic() < self._deadline:
            GLib.timeout_add(300, self._poll_pipewire)
        else:
            self._error(_("No camera was found"))
        return False

    def _launch(self, src) -> bool:
        if src.find_property("always-copy"):
            src.set_property("always-copy", True)
        try:
            sink_bin = Gst.parse_bin_from_description(_sink_caps(), True)
        except GLib.Error as e:
            self._error(e.message)
            return False
        self.pipeline = Gst.Pipeline.new("scanner")
        self.pipeline.add(src)
        self.pipeline.add(sink_bin)
        if not src.link(sink_bin):
            self.pipeline = None
            self._error(_("The camera couldn't be started"))
            return False
        sink = sink_bin.get_by_name("sink")
        sink.connect("new-sample", self._on_sample)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._on_gst_error)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self._stop()
            return False
        self.stack.set_visible_child_name("camera")
        return True

    def _on_gst_error(self, _bus, msg):
        err, _dbg = msg.parse_error()
        self._stop()
        self._error(err.message)

    def _error(self, text):
        self.error_page.set_description(text)
        self.stack.set_visible_child_name("error")

    def _stop(self):
        if self.pipeline is not None:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    # ------------------------------------------------- streaming thread --
    def _on_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        info = GstVideo.VideoInfo.new_from_caps(sample.get_caps())
        buf = sample.get_buffer()
        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK
        data = bytes(mapinfo.data)
        buf.unmap(mapinfo)
        w, h, stride = info.width, info.height, info.stride[0]
        GLib.idle_add(self._show_frame, data, w, h, stride)
        now = time.monotonic()
        if not self._busy and now - self._last_decode > 0.15:
            self._busy = True
            self._last_decode = now
            threading.Thread(target=self._decode, args=(data, w, h, stride), daemon=True).start()
        return Gst.FlowReturn.OK

    def _decode(self, data, w, h, stride):
        try:
            results = barcodes.decode(data, w, h, "RGBA", stride)
        finally:
            self._busy = False
        if results:
            GLib.idle_add(self._found, results[0])

    # ------------------------------------------------------ main thread --
    def _show_frame(self, data, w, h, stride):
        if self.pipeline is None:
            return False
        tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(data), stride)
        self.picture.set_paintable(tex)
        return False

    def _found(self, result):
        if self._done:
            return False
        self._done = True
        self._stop()
        self.on_result(result)
        self.win.nav.pop()
        return False

    def _fallback_image(self, *_a):
        self.win.nav.pop()
        self.win.nav.get_visible_page().activate_action("edit.scan-image", None)
