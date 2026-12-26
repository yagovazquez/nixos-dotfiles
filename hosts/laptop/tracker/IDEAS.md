# Tracker: ideas for later

## Workouts from Hevy and Fitbit (checked December 2026)

Goal: a Sport tracker in minutes whose activities fill in by themselves, e.g.
Gym (from Hevy) and Cardio (from the Fitbit Air). Each would be a new automatic
source next to `anki.py`, except that these need the internet, so results have
to be saved locally.

**Hevy: the easy one, start here if Hevy Pro is available**
- Public API at api.hevyapp.com. Needs Hevy Pro and a key from Hevy's settings.
- Gives workouts with their duration, plus exercises, sets and weights, and a
  feed of changes since a date.
- Without Pro: Hevy can export workouts to a file that `tracker` could import
  by hand. Not confirmed that the export is free on every plan.
  <https://help.hevyapp.com/hc/en-us/articles/38001424401943>

**Fitbit Air: possible, fiddly setup**
- The old Fitbit Web API was turned off on 2 November 2026. Its replacement is
  the Google Health API: <https://developers.google.com/health/about>
- Exercise sessions have start and end times and list the Fitbit Air as
  compatible. Sleep, heart rate and distance are there too.
- Google treats health data as restricted and normally asks for a security
  review. For one's own account, in the Google Cloud project's settings:
  - "Personal" user type: only the owner's account, no verification, no 7-day
    limit. Best option, but Google doesn't say whether it works with health
    data. **Try this first.** It can't be changed afterwards.
    <https://support.google.com/cloud/answer/15549945>
  - "Testing" status with yourself as test user: works on paper, but the sign-in
    expires every 7 days. <https://developers.google.com/health/setup>

**Decisions so far**
- Hevy for the gym, Fitbit for everything else. Skip a Fitbit session that
  overlaps a Hevy one, so nothing counts twice.
- Keys stay on the laptop, outside this repo (it's public).

**Open question:** is there a Hevy Pro subscription?

## Reading list (idea from December 2026)

Goal: keep track of the books, papers and articles read for Machine Learning,
and link them to the minutes already logged. Available in any tracker, so
German books would work too.

**Core, start here**
- Items with a title, a type (book, paper, article, course), an optional link
  or PDF, and a status: to read, reading, finished, dropped.
- A Reading panel under Today and This week with what's in progress, and a key
  (`r`) for the full list.
- When logging time, optionally pick the item and the page reached. That gives
  hours per book and an estimate of what's left. Logging without picking
  anything keeps working as now.
- On finishing, ask for a line or two on what was worth remembering.
- `o` opens the PDF in sioyek or the link in the browser.

**Maybe later**
- `tracker read <url>` to save something for later; for arXiv links, fill in
  the title and authors.
- Mark on the heatmap the days something was finished.
- Take the page and highlights from sioyek automatically. Not checked yet what
  sioyek stores.

**Left out on purpose:** ratings, tags and a pages-per-day goal. They add
upkeep, and page goals favour easy books over a hard paper.

**Open question:** log time against each item (suggested, always optional), or
just a simple list of what's read and to read?

## Smaller ones
- Count German videos automatically while the browser plays them, only for
  channels marked as German.
- Today's minutes and streak in waybar.
- A timer: `tracker start` / `tracker stop`, handy for University.
