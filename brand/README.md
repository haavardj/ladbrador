# Ladbrador graphical profile

The name is a pun: Norwegian *lad bra* ("charge well"), *-dor* ("the one
who does it", as in *matador*), and the Labrador, a loyal dog that waits
patiently and fetches. Ladbrador waits for the cheap hours and fetches the
power.

## Marks

| File | Use |
|---|---|
| `icon.svg` | The icon: a golden paw print with a lightning bolt in the pad. Used in Home Assistant and HACS. Reads down to 32 px, on light and dark backgrounds. |
| `logo.svg`, `dark_logo.svg` | Paw and wordmark. `dark_` has a light wordmark for dark backgrounds. |
| `badge.svg` | The mascot in a round badge: a golden Labrador fetching a charging plug. For the README, GitHub and social media, not for small sizes. |
| `mascot.svg` | The mascot on its own, without the badge. |
| `png/` | Rendered PNGs: icon and badge 256 and 512 px, logos 128 and 256 px high, transparent and trimmed. |
| `render.py` | Renders `png/` from the SVGs (needs Chrome and Pillow). |
| `build_badge.py` | Rebuilds `badge.svg` from `mascot.svg`, then runs `render.py`. Run it after editing the mascot. |
| `preview.png` | Logo, badge and icon on light and dark backgrounds. |

The integration ships the icon and logos itself, in
`custom_components/ladbrador/brand/`: `icon.png`, `icon@2x.png`,
`logo.png`, `logo@2x.png`, `dark_logo.png` and `dark_logo@2x.png`. Home
Assistant 2026.3 and newer shows them without a pull request to the
brands repository. `render.py` copies them there. The icon works on dark
backgrounds as it is, so it has no `dark_` variant.

## Colours

| Name | Hex | Use |
|---|---|---|
| Golden | `#F6C766` → `#E39B2D` | Paw and dog (gradient, top to bottom) |
| Ear | `#C98A2E` | Darker fur: ears |
| Midnight | `#14213D` | Bolt in the paw, wordmark on light backgrounds, badge background |
| Amber | `#FFB627` | Badge rim, highlights |
| Aurora | `#1FA88A` | Cable and collar |
| Snow | `#F4F7FB` | Wordmark on dark backgrounds, plug |

On dashboards: blue while Ladbrador controls the charger, green when the
car is done, yellow when it needs you.

## Type

The wordmark is set in Bahnschrift SemiBold, a DIN 1451 design like the
lettering on Norwegian road signs. The SVG names the font, so it renders
correctly only where Bahnschrift (or DIN Alternate) is installed; use the
PNGs elsewhere, or convert the text to outlines before publishing the SVG.

## Do not

- Recolour the paw or the bolt, or put the icon on a busy photo.
- Use the badge below 64 px; use the icon there.
- Stretch the logo or set the wordmark without the paw.
