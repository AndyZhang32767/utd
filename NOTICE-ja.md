# Japanese artist data attribution

`snapshot/ja-artists.json` is an extracted subset of the [EhPanda Tag Database](https://github.com/EhPanda-Team/ehpanda-tag-database) Japanese release asset (`ja.json`). The original asset's SHA-256 and URL are recorded in `dist/manifest.json`. UTD selects the artist namespace, extracts nonempty names, removes display markup and preserves original spellings. No machine translation is added.

- Japanese seed translations: EhPanda-Team, [seeds/ja.json](https://github.com/EhPanda-Team/ehpanda-tag-database/blob/main/seeds/ja.json), CC BY 4.0; upstream also credits the E(x)Hentai Japanese tag userscript by Nu.
- Upstream Japanese attribute translations: e-hentaidb.com, CC BY 4.0. The artist subset does not import attributes separately.
- Tag inventory and fallback original names: EhTagTranslation/Database, CC BY-NC-SA 3.0 China Mainland (see LICENSE-data.md).
- [CC BY 4.0 International license](https://creativecommons.org/licenses/by/4.0/).
- [Upstream source and license notices](https://github.com/EhPanda-Team/ehpanda-tag-database#sources-and-licenses).

The original licenses apply per source. UTD retains both language source and the fact that JM projections are unverified mappings, rather than claiming that these names are observed on JM.
