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

There is a catalog for each of the 23 interface languages of OrcaSlicer 2.5 (`localization/i18n` in OrcaSlicer's sources): Basque, Catalan, Chinese (Simplified and Traditional), Czech, Dutch, English, French, German, Hungarian, Italian, Japanese, Korean, Lithuanian, Polish, Portuguese (Brazil), Russian, Spanish, Swedish, Thai, Turkish, Ukrainian and Vietnamese. The plugin follows OrcaSlicer's interface language and shows English for any language it does not know.

Use the words OrcaSlicer and Creality use in your language for the printer, the CFS, filament and print settings. Buttons follow OrcaSlicer's form for your language: in Catalan, for example, the infinitive ("Desar", "Imprimir").

The screen must fit a narrow side panel about 400 pixels wide. Labels inside a CFS slot are the tightest: "Feeding" and "Unnamed" get about ten characters. Check your language at that width with the preview.

The catalogs other than English are machine translations and have not been reviewed by native speakers; corrections are welcome.
