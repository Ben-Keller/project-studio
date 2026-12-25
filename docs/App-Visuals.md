# App visuals during development

Treat visuals as part of finishing a user-facing feature. Any app can have a visual brief, including prototypes without a launcher entry or Git repository. Work locally. Nothing here registers, launches or publishes an app.

## Check for activity first

Run `python3 scripts/project_media.py --check` from the Studio source folder. Append an app ID to check just one. This read-only scan uses the registered local launch folders and needs no Pillow, Git or running apps. It compares UI filenames, sizes and modification times against the last baseline. The result tells you where to look. It cannot prove that a screen changed. A checkout can change timestamps, and live data or remotely deployed changes can escape detection.

- **Review** means inspect the named UI folders and compare affected screens with the brief. Refresh only the shots that need it.
- **Unchanged** means skip capture unless a known change outside the scan, a missing view or a direct request warrants it.
- **Manual** means verify the live site or locate the right source before making a claim. For unregistered prototypes, compare during UI testing.

For a shared repo or unusual layout, add one `Watch: apps/web` line per UI directory to SHOTS.md, relative to the app’s launch folder. These lines replace automatic directory selection. Dependency, build and test folders are excluded. Keep paths inside the app.

After inspecting the current UI and approving the existing or updated set, run `python3 scripts/project_media.py APP_ID --reviewed`. This records small folder fingerprints in the private media manifest. Reframing a picture never clears a UI change. Leave the baseline alone if review is incomplete.

## When to take pictures

- **First usable build.** Choose a stable app ID. Write a short brief for the person taking the next screenshots. Decide what a viewer should understand, then choose an overview, an interaction and its result.
- **Visible change.** During normal UI testing, check which shots the change affects. Recreate those states, capture replacements, and review them beside the unchanged shots. If nothing visible changed, skip the export.
- **Before a demo, release or handoff.** Compare the images with the current build. Check every crop at presentation size and the card at thumbnail size. Tell the recipient which views are current and which are still missing. If access or suitable data is missing, keep the last reviewed set and note the gap in the brief.

## One shared brief per app

Use the same local folder in Claude Code and Codex. From the Project Studio source directory, find `Project Media/APP_ID/SHOTS.md`. Read it directly or run `python3 scripts/project_media.py APP_ID --brief`. Edit that file in place. For a new app write the brief outside the gallery first, then import it once with `--guide`. Put a pointer to the brief in the app’s own development instructions when you have write access. Use a separate ID for each app in a project. Never infer registration from the presence of a folder.

Example for a mapping tool

```markdown
# Coastal atlas

Show how a reader can check one region against a national trend.

Feature: Regional comparison
Focus: 68 45
Portrait: 2 crop

Start with the public demo fixture, light theme, 1440 × 900 at 2×.
1. Open /atlas, reset the map and wait for labels and tiles to settle.
2. Select the coast and open the trend panel. Keep year and units visible.
3. Compare two regions in the table with the source line in frame.
Exclude account names, unpublished layers and precise private locations.
```

Keep the feature title under 56 characters. Focus is the horizontal and vertical percentage from the upper left. Portrait selects a numbered input and either a focal crop or the complete image with fit. Use fit for charts, legends and text that lose meaning when cropped. Record the actual route, fixture, theme, viewport, selections and any exceptions after a verified capture. Keep credentials out of the brief.

## Art direction for launcher cards

Choose a composition for the app and put one line such as `Cover: mosaic` in SHOTS.md. Choose by the material. Check the top right under Studio’s controls and keep important content clear of the dark lower edge. Review at 230 px wide as well as full size. The card and cover share the same composition. The numbered originals, board and portrait remain independent.

| Cover | Inputs in order | Best use |
| --- | --- | --- |
| solo | One lead | A strong single view or concept |
| pair | Two whole views | Chart comparisons and before/after |
| split | Two images, cropped | A landscape with a supporting detail |
| stack | Two whole views | Workspace behind a smaller interaction |
| inset | Full background and a smaller panel | A landing page and its result |
| mosaic | One main view and two supporting views | A three-step story |
| laptop | Desktop | Frameglass laptop |
| duo | Desktop, phone | Frameglass laptop and phone |
| trio | Desktop, tablet, phone | Frameglass device family |

Without a Cover line the exporter chooses solo for one image, stack for two screens, split for two other images, or mosaic for three. For composition-only edits, change the brief and rerun the app ID. No additional capture or registration is required.

Device covers reuse the rendered stills from Frameglass Multi-Device Studio under `~/Documents/Frameglass/native-reference/devices-3d`. Use genuine captures for each device. Keep desktop near 16∶10, tablet near 3∶4 and phone near 9∶19. The pipeline checks the plate and screen proportions before replacing a set. If a frame changes, review the placement or choose a different composition. Never stretch a desktop capture into a phone. See Frameglass’s device model credits in `src/renderer/native/assets/devices`.

## Device sets

In the local gallery select **Device renders**, **Phone views** or **Tablet views**. Expand **Device views** on a card to open the individual JPEGs. The private manifest retains source paths and checksums. Review the shot guide for dates, fixture limitations and any missing captures before sharing.

Keep a larger device set alongside the one to three editorial sources. On an existing pack, import approved screenshots from outside the gallery with the following command.

```sh
python3 scripts/project_media.py coastal-atlas --screen desktop=overview.png \
  --screen tablet=overview-tablet.png --screen phone=overview-phone.png \
  --screen phone-menu=menu.png --screen tablet-landscape=landscape.png
```

Add `Device render: duo` to SHOTS.md for desktop and phone or `Device render: trio` to include a portrait tablet. Choose `Cover: devices` if this render should become the Studio card. Otherwise keep the current composition and use devices.jpg separately. Named variants are never automatically placed inside a frame. For a full-page capture, specify the verified first viewport such as `Viewport phone: 412x915`. Preserve the actual width and do not stretch a landscape screen into portrait.

A normal refresh retains all imported device views. Refresh a single role with `--screen phone=updated.png`. Review all views against the current build before marking the app reviewed. Record the exact steps, source state and any reuse of older screenshots in SHOTS.md. A newly rendered mockup does not establish the date of a screenshot.

## Capture and export

Use the app’s existing preview or normal UI test session. Use approved sample data. Wait for fonts, transitions and data. Hide browser chrome, debug panels, notifications and file paths. Check for personal data, financial details and restricted materials. Keep originals in the app’s existing private media location outside the gallery. Never commit private captures.

Run from `~/Documents/Project Studio` with a local Python environment containing Pillow on macOS. Supply all selected images in order, including unchanged views. The first sets the cover. The caption describes the actual images. For a first export include the last line of options below. Omit that line on later updates.

```sh
python3 scripts/project_media.py coastal-atlas overview.png trend.png table.png \
  --kind screen --caption "Regional map, trend panel and public comparison table." \
  --guide /path/to/SHOTS.md --title "Coastal atlas" --code COAST
```

The project code is optional. Use photo or graphic for approved supporting assets. Use art with no images for an explicitly identified concept when no safe imagery exists. Never describe a concept or an enlargement as another screen.

To reframe the same sources, edit the brief and run `python3 scripts/project_media.py coastal-atlas`. If a source changed, review it and explicitly resupply the whole selection. Check the result in `Project Media/index.html`. Each pack includes a 16∶9 cover, a 4∶5 feature, a widescreen comparison board and a card preview. One source yields a full view and a detail on the board. Multiple sources appear together. Numbered JPEGs retain the original framing. Share only reviewed images, never the manifest with local paths. Earlier packs remain under History.
