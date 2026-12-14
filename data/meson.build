desktop_file = i18n.merge_file(
  input: configure_file(input: 'app.desktop.in.in', output: 'app.desktop.in', configuration: conf),
  output: app_id + '.desktop',
  type: 'desktop',
  po_dir: '../po',
  install: true,
  install_dir: get_option('datadir') / 'applications',
)

appstream_file = i18n.merge_file(
  input: configure_file(input: 'app.metainfo.xml.in.in', output: 'app.metainfo.xml.in', configuration: conf),
  output: app_id + '.metainfo.xml',
  po_dir: '../po',
  install: true,
  install_dir: get_option('datadir') / 'metainfo',
)

configure_file(
  input: 'app.gschema.xml.in',
  output: app_id + '.gschema.xml',
  configuration: conf,
  install: true,
  install_dir: get_option('datadir') / 'glib-2.0' / 'schemas',
)

install_data('icons/app.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/scalable/apps',
  rename: app_id + '.svg')
install_data('icons/app-symbolic.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/symbolic/apps',
  rename: app_id + '-symbolic.svg')
install_data('icons/hicolor/scalable/apps/cardholder-wallet-symbolic.svg',
  install_dir: pkgdatadir / 'icons/hicolor/scalable/apps')
install_data('style.css', install_dir: pkgdatadir)

desktop_validate = find_program('desktop-file-validate', required: false)
if desktop_validate.found()
  test('validate desktop file', desktop_validate, args: [desktop_file])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('validate appstream file', appstreamcli,
    args: ['validate', '--no-net', '--explain', appstream_file])
endif
compile_schemas = find_program('glib-compile-schemas', required: false)
if compile_schemas.found()
  test('validate schema', compile_schemas, args: ['--strict', '--dry-run', meson.current_build_dir()])
endif
