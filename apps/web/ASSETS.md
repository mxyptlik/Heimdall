# Web delivery assets — provenance and checksums (FE009 / FE006)

Delivery copies of the approved asset kit (`design/`, ASSET-20260924-01) for the web surface.
Masters stay in `design/`; these copies are byte-identical, recorded here so drift is detectable.
Do not regenerate or retouch the artwork, and do not swap provider logos.

Copied: 2026-09-25. Algorithm: SHA-256 of each delivery copy.

| Source (master)                              | Destination                                  | SHA-256                                                                   |
| -------------------------------------------- | -------------------------------------------- | ------------------------------------------------------------------------- |
| design/brand/exports/mark-light.svg          | public/brand/mark-light.svg                  | `157FAC4E8A83E947BF0EBA9FEA3DCE9E27B46D75B142B89C0B341A751CC8F3D4`        |
| design/brand/exports/mark-dark.svg           | public/brand/mark-dark.svg                   | `4F8EFDD8C991F42F58DF224457055FD64490A161C3A23E2E488FAA846C4831EF`        |
| design/brand/exports/mark-mono.svg           | public/brand/mark-mono.svg                   | `9D0E80048EBC6418FBC94D11A0A84DA144B007F39CD7BAEB1F7CDD83FE848A0E`        |
| design/brand/exports/mark-white.svg          | public/brand/mark-white.svg                  | `4110475950B04BC2E34638F4F014E71BCCE2105099DE272D43D26DF765989D83`        |
| design/brand/exports/favicon.svg             | public/brand/favicon.svg                     | `1954176CC4102150C863C436217F03DBABA8D4E760436511289FE12E97036C10`        |
| design/brand/exports/favicon-16.png          | public/brand/favicon-16.png                  | `66EF5762B9809AAC86D68880BBA71A38DA23C094217FE92A8FEA98A18EFF393B`        |
| design/brand/exports/favicon-32.png          | public/brand/favicon-32.png                  | `536A0246837080348822DF27C8E6BF672FEA1D4394328BA2155F8A50B1DDC778`        |
| design/brand/exports/app-icon-180.png        | public/brand/app-icon-180.png                | `C522950EA2ABA2C8B385E29A6E3444CEF00F0A2CD1D6005374A010C98B14FD83`        |
| design/brand/exports/app-icon-192.png        | public/brand/app-icon-192.png                | `4D23C819B7BC381E9D0906A2826870F11436DFB5E9F3C1A2563D44E0BD3DBCAD`        |
| design/brand/exports/app-icon-512.png        | public/brand/app-icon-512.png                | `4C8CFF3A67814C2503E81B5A4B7AFE4FAE7F890339DFD7D8158F5FF172AF5C26`        |
| design/illustrations/routing-overview.svg    | public/illustrations/routing-overview.svg    | `88632C5F6D8CA3EF70C15C13FB0C68F97C460EB1041EF3E983394BFBE22FD87E`        |
| design/illustrations/heimdall-hero-light.png | public/illustrations/heimdall-hero-light.png | `FF099CCF97050E32342EA28716BED7D9AA59C68F6162936F44D9F2AF5708563F`        |
| design/social/site-og.png                    | public/social/site-og.png                    | `450070B9F266A28E7BA2D16CC5AED0F5DC1B3C3252481692F50E0145748D52E6`        |
| design/social/docs-og.png                    | public/social/docs-og.png                    | `E1BA774B3345A50C50B02649E84AE8D38CBD5DFD1D381DFD7631DD8829D2F0E6`        |
| design/tokens/heimdall.css                   | src/styles/tokens.css (adapted)              | master `1DFD6F69E4D4E017263091516ECAE999251A6A4FD8FDC3B3570BB196B9C67010` |

## Usage rules

- The mark is used theme-aware via `<picture>` (`mark-light.svg` / `mark-dark.svg`), never inverted
  to simulate a dark asset.
- `favicon.svg` and the PNG icons are wired in `src/app/layout.tsx` metadata; social previews use
  `site-og.png`.
- The routing illustration is decorative; the adjacent text carries the meaning. It is a conceptual
  diagram, not a runtime architecture diagram.
- Fonts: the token/global CSS uses a documented system-font stack. No IBM Plex or other font is
  bundled; if one is packaged later its license must be pinned and retained.

## Not yet integrated

These delivery copies cover the FE009/landing scope. Remaining kit files (wordmarks, empty-state
illustrations, docs-og) are copied as needed by the cards that own their screens (FE028–FE033,
FE039–FE046). Layout/contrast/keyboard acceptance across breakpoints remains FE053/FE054.
