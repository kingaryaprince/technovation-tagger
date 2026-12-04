# Speaker Bureau: How It Works

The **Speaker Bureau** is the staff-only website for the Technovation Alumni Hub. Staff sign in with one shared password, then find alumni who are willing to speak at an event, compare them, and copy their emails. A second tab, **All Alumni**, lists everyone who filled in the intake form.

The website's code lives in the `search-app/` folder of this repository. This file explains what the site does and how to look after it. For the first-time setup on Render, see `TOTAL_README.md` in the same folder.

## What staff can do

### Speaker Bureau tab
1. **Choose filters with the Search or Filters bar.** Each filter is a searchable dropdown: click it, type a few letters, and click or press Enter to pick. Pick as many as you like. Chosen items appear under the dropdown and in the "Applied" row above the results, and each can be removed with its ×. Location and travel sits at the far left of the bar.
2. **Optional: narrow by keyword.** The search bar in the dark banner matches names, roles, places and bios. If you type the name of a tag, it offers to add it as a filter.
3. **Compare, shortlist, copy emails.** *Compare* puts two speakers side by side. *Add to shortlist* collects people, and *Copy all emails* copies them. The shortlist is shared between the two tabs and lasts until the browser tab is closed.
4. **View profile** opens the full profile in a pop-up on every screen. Close it with Close, the Esc key, or by clicking outside it.

### All Alumni tab
All alumni who have completed the intake, whether or not they are willing to speak. Search by keyword, and filter by Location, Speaker status, Topics, Career level, Skills, Languages, Audience and Speaking experience. Inside one dropdown a person needs *any* of the chosen items. Across different filters a person needs *all* of them. Keywords and filters work together.

### Staff notes
Every profile has a collapsible **Notes** section. Notes are shared by all staff, saved in the database, shown newest first, and stamped with the author's name, a coloured initials badge and the month and year. Names come from a dropdown (the `STAFF_NAMES` setting plus anyone who has already written a note), or someone can choose "Someone else" and type a name, which then appears in the dropdown for everyone. Names are not verified, so this is for coordination, not security.

### Site colors
The round palette button in the bottom-left corner opens **Site colors**. It lists seven colors, each with a color square and an editable hex code (for example Buttons and Selected Items #6F52C8). Changes show on the page straight away but are only kept when you press **Save**. Saved colors are used by **everyone** who uses the site.

- **Save** keeps the changes for all staff.
- **Reset to previous** undoes every change made since the last save.
- **×** in the top-right corner closes the panel. Closing it without saving undoes any unsaved changes.
- A warning appears when text on a color would be hard to read.
- If the colors cannot be saved, run `site_theme.sql` (see below). It also needs to be run again whenever this README says a new color was added.

| Setting | Default (Current) | Used for |
| --- | --- | --- |
| Buttons and Selected Items | #6F52C8 | Buttons, chosen filters, applied pills |
| Filter Titles and Matches | #D9E583 (Technovation Lime) | Filter titles, matched tags, step numbers |
| Missing Labels | #F69195 (Technovation Coral) | The "Missing" label and dashed missing tags |
| Accent Highlights | #A7D3F0 (Technovation Sky) | Filter bar and search bar glow, in-person travel pills, location pills, radius slider |
| Links | #0030EF (Technovation Electric) | Links and emails |
| Background | #F9F4EB (beige) | The page background |
| Banners | #1C1248 | The dark search banner and profile headers |

In dark mode the page background and link color switch to dark-friendly values unless a custom Background or Link color has been saved.

## How results are ranked

- Every chosen filter that a person matches is worth one point. Living inside the travel radius is worth one extra point.
- People are listed with the most points first, then the nearest, then A to Z. The **Sort** menu can change this.
- **Only people who match at least one chosen tag appear.** Someone who only lives near the event, with none of the chosen tags, is left out.
- **Strict match** shows only people who match every filter.
- **Missing** (coral label) lists the chosen filters a person does not match.

### Location and travel
Enter the event location (City, State, Country) and set the **travel radius**. Distance is measured in a straight line. Place lookups use OpenStreetMap, which allows about one lookup per second, so the first search for a new place can take a moment. Whole states and countries work: the site widens the radius to cover the area, so "Texas" finds someone in Austin. **Include virtual speakers** lists people outside the radius too, marked as Virtual. It can be switched at any time, including before a location is entered; it takes effect once there is a location. Alumni need their location converted to coordinates first (`python3 -m alumni_tagger geocode-locations`), otherwise the radius finds no one.

### Filters and where the data comes from
Filters come from the tags the tagger saved in the database (22 categories, grouped into Topic, Skills, Career level, Audience, Language and Speaking experience). **Career level** uses the `career_stage` category. A tag only appears in a dropdown once at least one person has it. The list of options is cached for 5 minutes and the alumni list for 5 minutes, so new responses can take a few minutes to show up.

## Files

| File | What it does |
| --- | --- |
| `server.py` | The web server: sign-in, search, notes, colors. Python standard library only. |
| `static/app.html` | The Speaker Bureau page |
| `static/alumni.html` | The All Alumni page |
| `static/shared.js`, `static/shared.css` | Pieces both pages use: searchable dropdown, profile pop-up, notes, site colors |
| `019_alumni_directory.sql` | Creates the function behind All Alumni |
| `016_alumni_notes.sql` | Creates the notes table and functions |
| `018_site_theme.sql` | Found in `sq folder`, creates the site colors table and functions |
| `requirements.txt` | Empty on purpose: no extra packages are needed |

The speaker search itself needs `005_speaker_search.sql`, which was already run before the files above.

## Database setup (Supabase)
Run each file **once**, in Supabase under SQL Editor > New query > paste > Run. All of them are safe to run again.
1. `005_speaker_search.sql` (speaker search and filter options)
2. `019__alumni_directory.sql` (All Alumni)
3. `016_alumni_notes.sql` (staff notes)
4. `018_site_theme.sql` (site colors)

If a feature says it cannot load, the matching file has probably not been run yet.

## Render settings
These are typed into the Render dashboard (Environment), never saved in GitHub.

| Name | Required | What it is |
| --- | --- | --- |
| `STAFF_PASSWORD` | Yes | The shared sign-in password. Use a long one. |
| `SUPABASE_URL` | Yes | For example https://abcdefgh.supabase.co |
| `SUPABASE_SERVICE_KEY` | Yes | The secret (service_role) key. Anyone with it can read the whole database, so never put it in GitHub or a message. |
| `STAFF_NAMES` | No | Names offered in the notes dropdown, separated by commas, for example Kayden, Arya |
| `GEOCODER_USER_AGENT` | No | Only if place lookups are refused: "YourApp/1.0 (you@example.org)" |

Service settings: Root Directory `search-app`, Build Command `pip install -r requirements.txt`, Start Command `python server.py`, Instance Type Free. The free tier goes to sleep after about 15 minutes without visitors, so the first page load after a quiet period can take up to a minute.

## Updating the site
1. Change the files in a branch and open a pull request.
2. Once it is merged into `main`, Render redeploys automatically. Watch the **Events** tab on the Render service until it says "Live".
3. If a change adds a new `.sql` file, run it in Supabase as well.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| "The database returned error 404" | A SQL file has not been run, or `SUPABASE_URL` is wrong. |
| "the key was refused" | `SUPABASE_SERVICE_KEY` is wrong or was rotated. Paste the new key in Render. |
| "No tags found yet" | Responses have not been loaded and tagged yet. |
| Someone does not appear in a location search | Run `geocode-locations`, and check the radius and that they match at least one chosen tag. |
| Site colors will not save | Run `site_theme.sql` (run it again after an update that adds a color). |
| Notes names missing | Set `STAFF_NAMES` in Render, then wait for the redeploy. |
| Signed out suddenly | Changing `STAFF_PASSWORD` signs everyone out. |
| Too many wrong passwords | The sign-in locks for 15 minutes. |

## Privacy
The site holds alumni contact details. Share the password only with staff, do not post emails outside the committee, and rotate `SUPABASE_SERVICE_KEY` if it is ever pasted somewhere public.
