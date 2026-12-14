project('cardholder',
  version: '0.1.0',
  meson_version: '>= 0.62.0',
  license: 'GPL-3.0-or-later',
)

# Change this one line to your own Flathub app ID (e.g. io.github.<user>.Cardholder),
# then rename the files under data/ that carry the ID (see README).
app_id = 'io.github.woidboy.Cardholder'

i18n = import('i18n')
gnome = import('gnome')
python = import('python')

py = python.find_installation('python3')
pkgdatadir = get_option('prefix') / get_option('datadir') / meson.project_name()
moduledir = pkgdatadir / 'cardholder'

conf = configuration_data()
conf.set('APP_ID', app_id)
conf.set('APP_PATH', app_id.replace('.', '/'))
conf.set('VERSION', meson.project_version())
conf.set('PYTHON', py.full_path())
conf.set('pkgdatadir', pkgdatadir)
conf.set('localedir', get_option('prefix') / get_option('localedir'))

subdir('data')
subdir('src')
subdir('po')

test('unit tests', py, args: ['-m', 'pytest', '-q', meson.project_source_root() / 'tests'])

gnome.post_install(
  glib_compile_schemas: true,
  gtk_update_icon_cache: true,
  update_desktop_database: true,
)
