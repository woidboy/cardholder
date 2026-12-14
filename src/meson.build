configure_file(
  input: 'cardholder.in',
  output: 'cardholder',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

configure_file(
  input: 'cardholder/config.py.in',
  output: 'config.py',
  configuration: conf,
  install: true,
  install_dir: moduledir,
)

install_data(
  'cardholder/__init__.py',
  'cardholder/barcodes.py',
  'cardholder/card_page.py',
  'cardholder/catima_io.py',
  'cardholder/db.py',
  'cardholder/edit_page.py',
  'cardholder/groups_dialog.py',
  'cardholder/main.py',
  'cardholder/models.py',
  'cardholder/scanner.py',
  'cardholder/widgets.py',
  'cardholder/window.py',
  install_dir: moduledir,
)
