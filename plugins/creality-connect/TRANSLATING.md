# Translating Creality Connect

Translations are in `creality_connect_locales/<locale>.json`, one file per language. The file name is OrcaSlicer's code for the language: `ru`, `zh_CN`, `de`, `pt_BR` and so on.

- `en.json` is the source. Every other file has the same keys.
- Text in braces, like `{name}` or `{max}`, is filled in by the plugin. Keep it as it is.
- Short texts sit on buttons and in narrow tiles. Keep them short.

To add a language, copy `en.json` to `<locale>.json` and translate the values.

Check your work:

```
python validate_locales.py
python dev_preview.py --language <locale> --printing
```

The first command reports missing or extra keys and broken placeholders. The second opens the screen in a browser with an emulated printer.

Simplified Chinese is a machine translation and has not been reviewed by a native speaker. Corrections are welcome.
