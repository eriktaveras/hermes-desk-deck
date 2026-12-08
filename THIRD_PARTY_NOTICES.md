# Third-party notices

Original project code and the procedural companion orb are MIT licensed; see LICENSE.
The generated enclosure meshes are included under that same license.

## Fonts and firmware dependencies

- The custom `deck_font_*` bitmap fonts derive from **Montserrat Medium**, copyright
  2024 The Montserrat.Git Project Authors. They include Latin-1 characters and
  panel pitch compensation. They use a different generated font name. The complete
  SIL Open Font License 1.1 is in [firmware/main/fonts/OFL.txt](firmware/main/fonts/OFL.txt).
- The `deck_fallback_*` fonts derive from LVGL's bundled Montserrat/Font Awesome
  glyph tables, with panel pitch compensation. **Font Awesome Free** is copyright
  (c) Font Awesome; its font glyphs use SIL OFL 1.1. See
  [Font-Awesome-OFL.txt](licenses/Font-Awesome-OFL.txt) and the upstream
  [Font Awesome Free license notice](licenses/Font-Awesome-Free.txt).
  Sources: [LVGL v9.1 built-in fonts](https://github.com/lvgl/lvgl/tree/v9.1.0/src/font),
  [Font Awesome Free license](https://github.com/FortAwesome/Font-Awesome/blob/5.15.4/LICENSE.txt).
- **LVGL 9.1.0** is MIT licensed, copyright (c) 2021 LVGL Kft. Its complete
  notice is in [licenses/LVGL-MIT.txt](licenses/LVGL-MIT.txt).
- ESP-IDF and its dependencies are fetched by the developer's build environment;
  their own upstream licenses apply. They are not vendored here.

Python and JavaScript dependencies are installed from the lockfiles, rather than
vendored. Their respective package licenses apply.

## Product names and artwork

Hermes, Herdr, Codex, ChatGPT, Claude, OpenCode and other product names identify
integrations. This community project is independent and implies no endorsement.
Vendor app-icon bitmaps and personal ChatGPT pet artwork are not bundled.
The community interface uses generic symbols and original procedural artwork.
