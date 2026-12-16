# Fitness

PercySafe has a fourth app inside it, beside the cameras, [Finance](finance.md) and
[Weather](weather.md): **Fitness**, opened from the drawer behind the top bar's menu button. It
is a training log built round one way of training: a peak set per exercise, written down as a
weight and the most reps done at it, and beaten week on week. It grew out of notes kept that way
in a notes app, and it reads those notes as its starting point.

| Tab | What it shows |
|---|---|
| **Today** | The phase (bulk, cut, maintain) and how long it has run, which workout has waited longest, [the body today](#the-body-and-runs) (a readiness score, steps, last night's sleep), the week in three numbers, and the workouts as doors: Chest, Back and Legs, then Shoulders and Arms, and a door to the [runs](#runs). The one that is up next says what it opens on. Below, the records lately set |
| **Lifts** | Every exercise, shelf by shelf, with its best set, its ladder in miniature and where it stands against its best. Add one by name; bring the notes in; [send a copy of the log](#moving-the-log) to another install |
| **History** | [A month as a calendar](#looking-back), each day something was trained lit in that workout's colour, what the month came to, and the month's workouts with what each came to. A workout opens onto its own page, where it can be deleted |
| **Progress** | The phase and how the lifts are holding up in it, bodyweight with the noise taken out, the week's sets drawn on the body, the last twelve weeks as a calendar, and each lift against its best |

A **workout** lists the exercises on its shelves with last time's peak set and today's target,
each with a still of [the movement](#the-figure-on-an-exercise) at the start of its row. A
tap opens one into its logger, in place, with the figure performing it above. Before the day's
first set the logger offers warm-ups up to the target as chips (`Progression.warmups`: half of it
for 8, 70% for 4, 85% for 2, in the exercise's own jumps and never under the bar), a tap loading
one without logging it; on a barbell it writes the plates a side under the weight (`Plates`, in
pounds, for a 45 lb bar). A set deleted from its chip is offered back under them for eight
seconds, or until the next set is logged. At its foot it is
finished, which keeps it, or [cancelled](#cancelling-and-deleting), which throws it away. An **exercise** has a page of its own: the target and
why, the ladder, the logger, strength over time, and an editor behind the pencil; the rest after
a set counts down at its head as it does on the workout. With a
heart-rate sensor connected (Android), the workout also shows the [heart rate](#heart-rate) live.

What a band records away from the app (steps, sleep, runs) is read from [Health Connect](#the-body-and-runs)
on an Android phone, which [sends it to the home server](#on-another-device) for the rest of that
login's devices, and is the one part of the app that isn't the app's own log. A run can also be
[recorded in the app](#recording-a-run) with the phone's GPS (Android).

## The model: a ladder

The notes were kept as a list per exercise, one line a weight:

```
Hack squat
- 290lbs - 12 reps
- 320lbs (3plates+25lbs)- 10 reps
```

That list is the model. An exercise's **ladder** (`Strength.ladder`) has a rung for each weight
ever used, with the most reps done at it; beating a rung, or adding one, is what progress is.
Everything else is read off the sets:

- **Sets** carry a weight in the exercise's own unit (`LoadKind`: pounds, pounds a hand, plates a
  side kept as total pounds, a machine's pin number, or bodyweight plus what was hung on), the
  reps, and when. A set from the notes with no date is a *benchmark* (`epochSeconds` 0): it
  counts toward the ladder and the all-time bests, and belongs to no week and no phase.
- **One scale** for comparing sets of different weights and reps: the Epley estimate,
  `load × (1 + reps / 30)`. It ranks sets within an exercise and can be turned round ("how many
  reps at this weight would beat that?"). It is never shown as a promise of a one-rep max.
- **Phases** are lines drawn through the log: a bulk, a cut or maintenance starts on a day and
  runs until the next one does.

## What to aim for

`Progression.nextTarget` turns an exercise's history into one target for its peak set, with a
line saying why. It is double progression: work the reps up through the exercise's band at one
weight, then add weight and start lower in the band.

| Situation | Target |
|---|---|
| Only the notes to go on | The heaviest rung whose reps were still inside the band: find the level again |
| Normal | One more rep than last session's best set |
| Top of the rep band reached | The next weight up (a rung already on the ladder if one is near, else the usual jump), at the reps that would beat last time |
| On a cut | Match last time. If the reps have fallen under the band, a step down in weight |
| Under 97% of the all-time best, not cutting | Rebuilding: two reps a session, since strength that was there returns faster than it was built |
| 18 days or more since it was trained | Ease in: 90%, 82%, 72% or 65% of the last numbers by how long it has been |

While a workout is open the target does not move: the sets being logged are the attempt at it.

The band and the usual jump are the exercise's own. On import they are read off its ladder (the
reps usually reached before moving up; the commonest gap between weights) and otherwise guessed
from its name; either can be changed on the exercise's page.

Why these rules:

- Adding reps and adding load build muscle about equally (Plotkin et al. 2022, PeerJ), and reps
  from about 5 to 30 all work when sets are taken near failure (Schoenfeld et al. 2017, 2021).
- In a deficit strength can be kept even as gaining muscle stalls (Murphy & Koehler 2022), and
  what keeps it is holding the load (Spiering et al. 2021). So a cut's target is to match.
- Lost strength comes back quicker than it was first gained: ten weeks off was regained in about
  five (Halonen et al. 2024). The ease-in steps and the rebuild pace are a coach's rules of thumb
  consistent with that, not a measured curve.

## Records, and cuts

`Strength.record` judges a set against everything before it on the same exercise:

- **All-time**: heavier than anything ever lifted, or more reps than were ever done at that weight
  or a heavier one (a rung beaten). The notes' numbers count as what there was to beat, and can't
  themselves be records.
- **Best of this cut / bulk**: short of all-time, the best set since the phase began. On a cut the
  all-time numbers are out of reach for a while; this is the one worth chasing.

A first set of an exercise, and a tie, are neither. A record flashes across the screen when the
set is logged, gold for all-time and the phase's colour otherwise.

Beside records, every lift has a **standing**: last session's best against the all-time best. It
is what the Progress tab's gauge averages ("93% of your best") and what the list at its foot is
sorted by, so that after a cut the lifts with the most ground to make up come first.

## The week on the body

`Volume.weekly` counts the last seven days' logged sets by muscle: a set counts in full for the
muscle its exercise is for and half for the ones that help, the counting that tracked growth best
across the studies pooled by Pelland et al. Each muscle has a band to land in for one hard session
a week (8 to 12 sets for chest, back and quads; fewer for smaller muscles). Only sets that were
logged are counted, so someone who writes down one peak set per exercise sees the shape of their
week here, not their true set count.

Bodyweight is tracked as a trend (`BodyweightTrend`): an exponentially smoothed weight, with a
weekly rate of change read against the phase. A cut is paced at 0.5 to 1% of bodyweight a week
(Helms et al. 2014), a bulk at 0.25 to 0.5% (Iraki et al. 2019).

## Looking back

**History** is the log as sessions (`WorkoutSession`, worked out by `FitnessBoardBuilder` with
everything else): each workout with the sets logged in it, and, for sets logged from an
exercise's page with no workout open, one entry a day ("Outside a workout"). The notes' own
numbers are no session: they are what there was before the log.

- **The month** is a grid of days in weeks that begin on Monday. A day something was trained is
  filled with its workout's colour (the legend under the grid names the ones in view), a day with
  more than one session carries a dot for each (up to three, all a square has room for), and
  today is ringed. The arrows walk back as far
  as the log goes and forward no further than now; off the present month, **This month** comes
  back to it. A workout is filed under the local day it began, whenever it ended, and that day and
  its time of day are read by the offset from UTC at that moment, not today's: a workout from
  July keeps its day and its hour when it is looked back on after the clocks have changed.
- **Under the grid**, what the month came to: workouts, sets, hours and records. A day's loose
  sets are in the sets and the records, but aren't counted as a workout.
- **The list** is the month's sessions, the latest first: what it was, when it began, how long it
  ran, and its sets, exercises and volume in a line, with a trophy and a count where records were
  set. A tap on a lit day narrows the list to that day; **Whole month** brings the rest back.
- **A session's page** has the same numbers larger (time, sets, reps, volume, exercises,
  records), its heart if a sensor was on for it (average, peak, time in each zone), and every set
  under its exercise in the order they were logged, the records among them marked. An exercise's
  name opens its own page. The workout in progress isn't looked back on: its entry in the list
  says so, and a tap carries on with it.

**Volume** is every rep times its weight (`Strength.poundsMoved`): a pair of dumbbells counts
both hands, a bodyweight movement the body and what was hung from it. A machine counted by its
pin number isn't pounds and is left out, and the page says so where that applies. Like the
week's sets it is only what was logged, so for someone who writes down one peak set per exercise
it is the shape of a session, not its whole tonnage.

### Cancelling and deleting

- **Cancel workout**, under Finish on a workout in progress, throws it away as though it had
  never been started: the sets logged in it go, its heart goes, and a record one of those sets
  was is no record any more. It takes a second tap, which says how many sets would go. A workout
  with nothing logged in it yet has only the one button, and closing it leaves no trace.
- **Delete workout**, at the foot of a session's page, does the same to a finished one, again on
  a second tap. For an "Outside a workout" entry it deletes that day's loose sets.

Either is one transaction in the database (`FitnessDao.removeWorkout`: the sets, the heart, the
workout), so one cut off part-way leaves the workout whole. There is no undo. A workout that was
[sent as a copy](#moving-the-log) beforehand comes back if that copy is brought in again, since
a copy adds whatever the log hasn't got.

## Outside the app

A workout in progress goes on being shown once the app is put away: on the phone's Lock Screen and
status bar, in the iPhone's Dynamic Island, and at the top of the Mac's screen. Each shows the same
three phases the workout's own page does, and says the same words in the reader's language
(`fitness/live/LiveWorkoutCopy.kt`, `strings_fitness_live.xml`):

| Phase | Headline | Under it | The time |
|---|---|---|---|
| Between rests | "Chest day" | the exercise in hand and its last set, or before the first set what to start on | how long the workout has gone, counting up |
| Resting | "Resting after Bench press" | what comes next, with today's target | the rest counting down, and a ring or bar draining |
| Rest's up | "Rest's up" | the exercise to go back to | "Go" |

Where a sensor is on, the heart rate rides along ("128 bpm · down 24" during a rest). While a rest
counts there are three buttons, **−15**, **+15** and **Skip rest**, which act on the very rest the app
shows: there is only one, the process's own (`LiveWorkouts`), so a rest skipped from the Lock Screen
is skipped on the page too. A tap anywhere else opens the workout full screen
(`homesafe://fitness?page=workout`, `FitnessDeepLink`), over whatever the app had up.

- **Android**: an ongoing notification that Android 16 promotes to a Live Update: at the top of the
  shade and the Lock Screen, and a chip in the status bar that counts the rest down (between rests,
  the workout's time; once it is over, "Go"). While resting it is a progress bar in the workout's
  colour. It is kept up by `WorkoutSessionService`, a foreground service of the `health` type, which
  keeps the app running with the screen off, so the rest's end buzzes on time (the phone is held
  awake for the rest's countdown only) and the heart-rate sensor stays linked through the workout.
  Android starts that type only once the app may read heart rate (Health Connect, asked for with
  the health store) and `connectedDevice` once a Bluetooth sensor may be linked; with neither, the
  same notification is posted without the service, and lasts as long as Android keeps the app.
  When a rest runs out with the app away, a second notification on its own channel ("Rest over")
  buzzes once, with no sound, and goes after two minutes. With the app in front, the page says it.
  `LiveWorkoutSurface.android.kt`; logcat `HomeSafeWorkout`.
- **iPhone**: a Live Activity (`iosApp/WorkoutWidget`, an extension of its own) on the Lock Screen
  and in the Dynamic Island: the badge and the time when small, the whole card with its buttons when
  held open. The countdown, the stopwatch and the ring are drawn by the system from dates, so they
  keep time with the app asleep; the activity is stale from the rest's end, which is when it is
  drawn as over. An app asleep can't say when a rest is over, so a local notification is scheduled
  for that moment and moved with the rest; it is the app's one notification with a sound, since an
  iPhone only buzzes for those (with the ring switch off, it is the buzz alone), and it stays off
  the screen while the workout's page is up. The buttons are App Intents run in the app
  (`WorkoutRestIntents.swift`); started afresh just to run one, with no workout in hand, the app
  changes the activity by itself.
- **Mac**: an island under the menu bar, where a MacBook's camera notch is, shaped like the
  iPhone's (`LiveWorkoutIsland`, drawn in `desktopApp/.../WorkoutIsland.kt`). It floats over every
  app while HomeSafe's window is away (behind another, minimised or closed) and opens out under the
  pointer into the rest's buttons, a way into the workout, and one to hide it until the next rest.
  The menu-bar icon becomes the rest's ring while one counts, and its menu leads with the workout
  and its buttons. A rest that runs out with the window away says so in Notification Center.

The first time a workout starts, the app asks to notify (Android 13 and up, and the iPhone): that is
how all of the above but the Mac's island is shown. Refused, the workout carries on without them.

A workout left in progress when the app was stopped is followed again as soon as the app starts,
not only once the fitness app is opened, so its notification and Live Activity come back on their
own. One left open past eight hours is taken off them, as it is no longer the one in progress.
On Android, where showing it keeps the app running, one nobody has touched for an hour (no set
logged, no rest, the app not in front) is taken off sooner, and the heart sensor's link is let go
with it: a workout forgotten in a pocket would otherwise hold the phone awake until those eight
hours were up. It is still open, and its notification comes back when the app is opened. While it
is up, a new heart reading alone redraws the notification at most every ten seconds.

**Not yet tried on a real phone**: the Live Update and its service have been built and are tested
through the shared code, and the Live Activity builds and draws in its previews, but neither has
been run on a device. Android's promotion depends on the phone (Android 16, and the OEM's rules).

## Heart rate

A workout can show the heart rate live, with the zone it is in, from a Bluetooth heart-rate
sensor. It was built for a Google Fitbit Air, a band with no screen and nothing an app can ask
it for directly, which can be made to behave like a chest strap; any sensor that speaks the standard Bluetooth Heart
Rate Service (0x180D, notifying on Heart Rate Measurement, 0x2A37) works the same way. **Android
only for now**: on iOS, the desktop and the web the port answers "unsupported" and none of this
is shown.

### Setting it up

1. In the Google Health app, open the band's **Connections** and set **Share heart rate** to
   **Always visible**. With sharing off the band doesn't advertise at all and can't be found.
2. In PercySafe: tap **Heart rate** at the top of the fitness app's Today page, beside the
   phase (or the heart button beside the counts on a workout, or **Progress → Heart rate and
   zones**), then **Find my sensor**. Android asks for the *Nearby devices*
   permission here, at the tap, and not before. Pick the band from the list; it is remembered.
   The first time, Google Health may put up its own request to approve the sharing, and Android
   may ask to pair: say yes to both.
3. On the same page, give the zones a maximum heart rate, or an age to estimate one from.

From then on the band is found by itself whenever the fitness app is on screen. It is looked for
by the address it was chosen at, and after six seconds of not hearing that, by its name: a
wearable may change the address it advertises from. Two bands of one name in the same room can't
be told apart that way; **Forget this sensor** and choosing again settles it. While it is
reading, the pill on the Today page shows the beats a minute, in the zone's colour.

The band keeps a link to the phone for Google Health, and while that link is up it often stops
advertising, even with sharing on, so a scan alone can sit on *Looking* for good. Each look
therefore also asks every device the phone is already linked to whether it offers the Heart Rate
Service, and connects over that same link when one does. (Other linked devices, a car's phone
key for one, are asked too: a lookup of services the phone already has on file, nothing more.)
`adb logcat -s HomeSafeHeartRate` says which way the band was found: *Heard a heart-rate sensor*
from a scan, *Already linked to a heart-rate sensor* from a link.

A look lasts fifteen seconds. One that hears nothing is followed by a rest (five seconds, doubling
to a minute) before the next, so a band that isn't there (left at home, flat) doesn't keep the
radio scanning for as long as the sensor is wanted; one that comes back is found within about a
minute.

### Zones

Five zones of ten percent each from half of the maximum heart rate: 50–60, 60–70, 70–80, 80–90
and 90–100% (`HeartZones.FLOORS`, the one place the thresholds are kept). This is the five-zone
convention heart-rate monitors use (Polar's "sport zones"), chosen so the number means what it
means on other equipment. It is a convention, not a measurement of the person: ACSM's intensity
classes draw slightly different lines (Garber et al. 2011), and real thresholds are found by
testing.

| The maximum | |
|---|---|
| Entered | Used as it is |
| Estimated from age | `208 − 0.7 × age` (Tanaka, Monahan & Seals 2001). A population average: about ten beats out either way for a given person |
| With a resting rate | The same percentages of the *reserve* between resting and maximum, added back on (Karvonen et al. 1957), which lifts the easy zones most |

The age is whatever is entered on the page; nothing about the lifter is built in.

### On a workout

- **The panel** over the exercise list: a heart beating in time with the wearer's, the beats a
  minute in the logger's big numerals, and the zone as a block of its colour (grey, blue, green,
  orange, red) with its number in it, sized to be read from a phone on the bench. Under them the
  five zones as a strip with the time spent in each.
- **A change of zone** is said once: the panel's edge thickens in the new zone's colour, a line
  says "Up to zone 4 · Hard" for four seconds, and the phone buzzes (long for up, short for
  down). No sound. A zone only counts once the readings have stayed in it for four seconds
  (`ZoneTracker`), so a heart rate sitting on a line doesn't buzz at every beat.
- **During a rest** the timer shows the heart coming back down: the highest it read since the
  set, what it reads now, and the zone it has fallen to.
- **Afterwards**, Today shows the last workout's heart: average, peak, and time in each zone;
  and any workout's is on its page in History. Only the totals are kept (one row a workout); the
  readings themselves are not stored.

Readings are approximate. An optical sensor on the wrist can read wrong while a bar is gripped
hard, so the numbers are a guide and nothing in the progression rules uses them. A reading of 0,
one the band marks as off the skin, or one outside 30–240 is shown as no reading.

### When it stops

**The heart rate is followed while the fitness app is on screen, and through a workout in progress
where the app is kept running for it** (on Android, the workout's foreground service; see
[Outside the app](#outside-the-app)). Otherwise, when the phone is locked, the screen times out, or
another app comes in front, the link is let go, and it is found again (a few seconds) on coming
back. So that a workout isn't cut off
by the screen timing out between sets, the screen is kept on while a workout is open and the app
is in front (`KeepScreenOn`: the view's flag on Android, the idle timer on iOS), for as long as
something is happening in it: through a rest counting, and for ten minutes after the last set,
rest or touch of the app. After that it times out as it would anywhere, so a workout forgotten on a
bench doesn't hold the screen on for hours. It times out as usual everywhere else, and locking the
phone still lets the link go. Zone alerts therefore only
happen with the app in front. Time in zone counts only time the sensor was really reporting: a
gap of more than five seconds between readings adds nothing, so a workout done mostly with the
screen off will show a short "recorded" time, not a wrong one.

If the link drops mid-workout (out of range, band off) the panel says so and the app keeps
looking, backing off from two seconds to thirty. A link that has said nothing for twelve seconds
is treated as dropped without waiting for Android to notice.

## The body, and runs

What the band records when the app isn't looking, it gives to the Google Health app, and Google
Health can write it into **Health Connect**, Android's store of health records on the phone.
The fitness app reads it from there, on Android. It only reads. What it reads goes to the home
server and nowhere else, so that [the same login's other devices](#on-another-device) can show it;
none of it is kept on the phone: Health Connect is asked again each time the fitness app comes on
screen, at most once a minute.

### Setting it up

1. In the Google Health app: **Connections → Partner apps → Health Connect**, switched on, with
   the kinds to share ticked. The band syncs through the phone about every quarter of an hour.
2. In PercySafe: the **Body** card at the top of Today has **Connect Health Connect**. Android
   puts up its sheet here, at the tap, with each kind of record to allow or refuse by itself:
   steps, sleep, heart rate, resting heart rate, heart rate variability, exercise, distance,
   calories and elevation, and (where the phone offers it) history older than thirty days.
3. After two refusals Android stops showing the sheet. Once asking has come to nothing twice the
   card says so and offers **Open Health Connect**, which is the app's page in Health Connect's
   own settings. The same button is on the card whenever some kinds are shared and others
   aren't (the sheet is only for the first asking), and at the foot of the runs page.

A kind switched off in Health Connect is gone from the screens the next time it is read, an open
run's heart rate included. A kind that is still shared but couldn't be read just then keeps what
it last showed, and the card says it may be behind.

Until Health Connect has said what is shared (each time the app is opened afresh) the card reads
"Reading Health Connect…", and it goes on saying so once something is shared and the readings are on their way:
it offers **Connect Health Connect** only when Health Connect has said nothing is. A Health
Connect that can't say what is shared just then leaves the card as it was.

On Android 13 Health Connect is an app from the Play Store, and the card offers to get it; from
14 it is part of the system. The page Health Connect links to for "why does this app want my
data" is `HealthRationaleActivity`, which Android requires before it will show the sheet at all.

### On another device

A device with no health store (a Mac, an iPhone or iPad, since the app reads no HealthKit) shows
what this login's phone last read. Today's Body card, the runs door and the runs page are the same
as on the phone, and the card says when it was read: *Read on your phone: Today, 2:14 PM*.

- **What goes**: everything read. Steps (the last week), sleep with its stages, resting heart rate
  and variability (the last thirty days or so), and every run of the last sixteen weeks with its
  totals, its heart rate and stretches of distance, and its route. A route Health Connect only hands
  over when asked goes once it has been asked for on the phone; before that the run has no route
  elsewhere, and can't be asked for from there.
- **When**: only while the fitness app or the drawer is on screen on the phone, after each read.
  There is no background job, so with the phone's app unopened since yesterday the other devices
  are as of yesterday. The score is worked out where it is shown, from the same readings, so last
  night is still last night: until the phone has sent one, the Mac says **Waiting for last night**
  and not yesterday's number. A day's steps stand at whatever they were when last sent.
- **Whose**: the Frigate login, the `owner` of [the log](#on-the-server). One login can't read
  another's. Signed out, a device holds none of it, and nothing is stored on a device with no store:
  it is asked for each time, so with no connection there is nothing to show.
- **What the server holds is a copy, and only that.** A snapshot replaces the last one whole
  (`fitness_health` in `relay/relay.py`), so a kind switched off in Health Connect is gone from the
  server with the next read. A run's track (`fitness_health_tracks`) is held only while the snapshot
  lists it, by the fingerprint it was sent with: a track read under what is no longer shared goes
  with the snapshot that says so, whether or not its replacement ever arrives, and one that has aged
  out or been deleted goes too. It is in `relay.db` as plain JSON, as the log and the finance tables
  are, and so in the nightly copy of that database.
- **Taking it away**: all of it goes when Health Connect shares nothing with the app any more, the
  next time Fitness is opened on that phone. Uninstalling the app doesn't reach the server: that
  takes a query against `relay.db`. Only the install that sent a copy can clear it this way (by its
  `DeviceIdentityStore` id), so a debug build beside the release one, never let into Health Connect,
  doesn't wipe it. There is no switch: a phone with Health Connect allowed sends what it reads.
- **More than one phone**: whichever read last stands. Android with Health Connect not allowed or
  not installed still offers to connect or to get it, and doesn't show another phone's copy.

**How it goes** (`HealthUploader`). After a read that got everything it asked for, `HealthViewModel`
sends the readings behind the screen (`PUT /fitness/health`), and nothing on the phone waits for it
or says how it went. A read where a kind failed isn't sent, since a kind missing from a snapshot
means it stopped being shared. The same readings again aren't sent for fifteen minutes. The answer
says which tracks the server has, each by a fingerprint of what it depends on (the run's end,
distance and average heart rate, its route access, whether heart rate and distance are shared), and
the phone reads and sends those missing or changed (`PUT /fitness/health/track`), ten a pass, newest
first, since each takes several calls to Health Connect. The server refuses a track the snapshot
doesn't list by that fingerprint, so one on its way from before a change isn't kept. A run whose
track has changed has none on the other devices until it is sent again, which is the safe way round.
A route handed over when asked can't be read again, so it isn't in its run's track: it is kept beside
it under an id of its own, and stays until the run stops being shared or its route access changes.
It is held in memory until the server says it has it, and tried again with each send, so one asked
for offline goes once the phone is back in touch, unless the app is closed first. The heart through a run
[recorded in the app](#recording-a-run) goes the same way, read again each hour for two days since
the band may yet sync it, under an id made of the run's minutes.

**How it is read** (`RelayHealthSource`). `AppGraph` gives a platform with no store a `HealthSource`
that answers from `GET /fitness/health` (`HealthAvailability.REMOTE`). So `HealthViewModel`, the
score and the screens run as they do on a phone, with `fromPhoneAtEpochSeconds` set: what can only
be done on the phone (connecting, **Open Health Connect**, **Show the route**) isn't offered. With
no snapshot on the server it is as though there were no store, and none of this is shown.

### Readiness

A score out of 100 for how ready the body looks for hard training today, in a ring on the Body
card with the readings behind it. It is this app's own (`ReadinessScore`), a plain one, and
**not Fitbit's "Daily Readiness"**, which is worked out on Google's servers and isn't written to
Health Connect.

| Part | Weight | How it is scored |
|---|---|---|
| Heart rate variability overnight (RMSSD) | 40% | Against this person's own last 28 days, on its logarithm: 75 when it is what is usual, 25 more or fewer for each standard deviation above or below |
| Resting heart rate | 30% | The same, turned over: lower than usual is better |
| Last night's sleep | 30% | Time asleep: 100 at eight hours or more, 0 at four or fewer, even between |

- The score is the weighted average of whichever parts there are. 80 and up reads **Ready to
  push**, 55 to 79 **Steady**, under 55 **Take it easy**.
- Variability and the resting rate are held against one's own baseline and not a population's,
  and variability on its logarithm, after Plews et al. 2013. Neither is scored until there are
  seven days to compare with; until then the score is sleep's alone and the card says it is
  still learning. A standard deviation is never taken as smaller than a floor (about 8% for
  variability, 1.5 beats for the resting rate), so a week of near-identical nights doesn't make
  an alarm of one ordinary night.
- Seven hours is the least recommended for an adult (Watson et al. 2015); eight is the mark
  used here for someone training.
- It needs something from last night: the sleep itself, or the variability measured in it. A
  reading after six in the evening belongs to the night ahead. Before the band has synced in the
  morning the card says **Waiting for last night**, and shows no number sooner than a stale one.
- A night is the longest sleep that ended on that day, so an afternoon nap doesn't stand for the
  night before it; a sleep of under an hour is nobody's night. Its day and its two times are
  read in the offsets from UTC the tracker recorded it in, so a night away from home, or across
  a change of the clocks, reads as the clock by the bed did.

It is a guide. Nothing in the [progression rules](#what-to-aim-for) reads it.

### Steps and sleep

- **Steps**: today's count, the last seven days as bars with today's lit, and what a day usually
  comes to (the days before today the band was worn on). The count is Health Connect's own
  total, which counts a step once when both the phone and the band saw it.
- **Sleep**: last night's time asleep, the night as a bar of its stages (deep, REM, light, then
  awake, the deeper the fuller the colour), when it began and ended, and the average of the week
  before it.

A kind that isn't shared says **Not shared** on its tile, which is a different thing from there
being nothing to show.

### Runs

A run is [recorded in the app](#recording-a-run) with the phone's GPS, or the band records one
(or the Google Health app does), and it turns up behind the **Runs** door on Today once the band
has synced: this week's miles and the last run in a line on the door, and behind it:

- **The runs page**: this week in three numbers (miles, runs, time), the last eight weeks' miles
  as bars (Monday to Sunday, this week's lit), and every run of the last sixteen weeks, the
  latest first: what it is called (by the part of the day it began in: Morning, Lunch,
  Afternoon, Evening, Night), when, how far, its pace and how long, and the heart's average.
  The **longest** and the **fastest pace** (over a mile or more) carry a trophy once there are
  two runs to choose between; a treadmill run says so.
- **A run's page**: distance, pace and time large; the heart's average and maximum, calories,
  cadence, climb and steps under them; then, once its track has been read:
  - **The route**, on a street map (Settings, [Maps](maps.md), says whose) fitted to the whole of
    it, with its start ringed and its finish dotted: drag or pinch to look around. The tiles tell
    that map's server roughly where the run was, which is to say roughly where the runner lives.
    With no tiles to be had the line stands on plain ground. The same map follows a run being
    recorded, there not to be dragged. Health Connect hands another app's routes over one at a time, each when asked:
    **Show the route** puts up its sheet, which also offers to allow all of them.
  - **Heart rate** through the run as a line over bands of the [zones](#zones)' colours, and the
    time in each zone. The zones are the ones set on the heart-rate page; with none set the page
    says so and links there. A reading stands until the next one, for up to five minutes.
  - **Splits**, mile by mile: the pace, a bar that is longer the quicker the mile, and the
    heart's average through it, with the part of a mile the run ended on as its own row. A mile
    mark that falls inside a stretch of recorded distance is taken as that far through it.
    Splits are only shown when the distance came in at least three stretches a mile; coarser
    than that, where a mile began would be a guess.

Miles, and feet for a climb, as the weights are pounds. Pace is moving time over distance: what
the run was paused for is left out when the tracker says. A run's totals and its track are both
read from the app that recorded it, so a second tracker worn on the same run isn't added in;
what that app recorded none of is taken from whichever did. The heart-rate line breaks where the
band lost the wrist for more than five minutes.

### Not counted as runs

A band decides a run has begun from the wrist alone, and calls a brisk walk or a set of lunges
with the heart up a run. Health Connect hands those over as runs. The app sets them apart
(`Runs.notRunReason`), in this order:

| Left out as | When |
|---|---|
| **Workout** | More than half of it fell inside a workout logged here |
| **Workout** | Ten minutes or more that covered under a quarter of a mile |
| **Walk** | Slower than 15:00 a mile the whole way (an easy jog is 10 to 13, a brisk walk 15 to 17) |
| **Walk** | Under 130 steps a minute (the slowest jog is about 150) |

A treadmill session's distance is the band's guess from its steps, so it is judged by its steps
a minute alone; one with neither distance nor steps has nothing to go by and stays a run. What
was left out is listed under **Not counted as runs** at the foot of the runs page, and still
opens onto its own page, which says why. It counts toward no miles, no week and no record. A run
recorded in the app is a run whatever its pace.

### Recording a run

**Start a run** at the head of the runs page records one with the phone's GPS (Android only:
on iOS the button isn't there). The first time, Android asks for the phone's location ("while
using the app") and, from Android 13, to show notifications; the live page opens once that is
allowed, and the runs page says so where it isn't. A run is then:

- **The live page**: how long it has been moving, large, as a stopwatch; the distance, the pace
  of the last half minute and the average; the route so far; **Pause** and **Resume**, and
  **Finish run**. **Throw this run away** is only there while it is paused, and takes a second
  tap. Back leaves the page and the run goes on; the runs page and the door on Today say a run is
  being recorded and lead back to it.
- **With the screen off**: a foreground service of the location type keeps the app running,
  with an ongoing notification of the time (ticking by itself) and the distance. A tap on it
  brings the app back. Only the location "while using the app" is asked for: a foreground
  service started from a tap may go on using it with the screen off. While the run stands paused
  the GPS is asked for a rough position every fifteen seconds instead of a precise one each second
  (the service stays up, as it couldn't be started again with the screen off), so the first
  position or two after **Resume** may be rougher. Nothing runs once the run is finished.
- **Measured** (`RunTracker`): fused location at its highest accuracy, about once a second. A
  position less sure than 30 m is passed over; a step under about half how sure the two
  positions are (never under 3 m) is the GPS wandering about someone standing still and waits
  for the next; a step faster than 10 m/s from the last position in line with the run is a jump,
  and so is any position after it nearer where the GPS jumped to than to that one. A jump is
  passed over, unless nothing in line with the run comes for half a minute: then the run is
  started again from there, with nothing added for the leap. Nothing counts while paused, and
  the first position after resuming is started from afresh. The distance is kept in stretches of
  at least five seconds, which is what the splits are cut from, and a split is timed without the
  pauses inside it.
- **Kept** as what happened (each position, each pause and resume) in a database of its own on
  the phone, `fitness_runs.db` (`FitnessRunsDatabase`), written every ten seconds or so. The
  distance, moving time, splits and route are worked out again from those when the run is
  opened. Positions go nowhere else. A run the app was stopped in the middle of is finished where
  its positions stopped the next time the app starts; one that never got 50 m is thrown away.
- **Ended, whether or not anyone ends it** (`RunEnds`): a run is kept as ending where the
  running stopped, when it went on being recorded five minutes or more past that. So a run
  finished from the kitchen half an hour later is the run it was, and its page says so: *Ended
  for you where the running stopped*. A run nobody finishes at all ends itself once the phone has
  gone nowhere for half an hour (or the run has stood paused that long), which also stops the GPS.
  Where the running stopped is told half a minute at a time:
  - by the **phone's positions**: ground covered at a jog or better (15:00 a mile; for a
    recording with hardly any jogging in it, a walk, six tenths of its own usual speed), and no
    faster than 7 m/s, which is a car. A stop of under five minutes is part of the run. Running after a longer stop counts
    when there are two minutes of it. Slowing to a walk and stopping is the end of the run, for
    two minutes at most: the walk home isn't;
  - by the **heart**, once the band's readings are in Health Connect: ground covered at a
    runner's speed with the heart down under three quarters of what it ran at (through the first
    ten minutes of going) is a ride home, unless the band's own session says it was still the run;
  - by the **band's session** of the same run: with no heart to tell by, ground covered more than
    two minutes after the band stopped isn't the run. Where the phone had no position at all, the
    band's session says whether it was still going, or the heart alone; with neither, nothing
    says the running had stopped, and the run isn't cut there.

  The recorder does this by the positions when the run is finished. The heart and the band's
  session are held against it when Health Connect is next read (`HealthViewModel.settleRuns`),
  again every quarter of an hour through the run's first day as the band syncs, and that is also
  what puts right a run recorded before any of this. A run only ever gets shorter, and nothing
  recorded is thrown away: the run is worked out from its events up to its end, and the rest stay
  where they are, down to a last one saying when the recording was finished. Between devices the
  earlier of two ends stands (`FitnessLogSyncImpl`). There is no putting a shortened run back from the app yet.
- **One run for the process**: the run being recorded is held for the whole process
  (`LiveRun`), not by the app graph. Android builds the graph again with the Activity (left
  with Back and opened again mid-run, say) without stopping the old one, so the recorder on the
  new graph takes up the run in hand, and runs are finished as cut short only once a process.

A recorded run is in the list with the band's, marked **Recorded on this phone**, and opens onto
the same page: its route, its splits, and the heart rate through it from Health Connect where
heart rate is shared (a band's, read for the minutes of the run). Where the band recorded the
same run too (more than half of the shorter of the two spent in the other), the two are one run:
the distance and the time are the phone's, the heart, calories and steps the band's. A recorded
run can be deleted from its page, at a second tap; one read from Health Connect is Health
Connect's, and stays.

The database is apart from the app's main one because that one has as many tables as Room can
check in one generated method (two more and its `onValidateSchema` is past the JVM's 64 KB a
method), and because a run is the owner's own record: unlike that database's caches it is never
thrown away to get past a migration. A change to its tables needs a migration written for it.

### What it can't do

- **It has never been run against a real Health Connect.** `HealthSource.android.kt` compiles
  against the library and everything above it is tested against a fake, as the heart-rate radio
  was: which records Google Health really writes for a Fitbit Air (whether there are stages,
  variability, distance fine enough for splits, routes) is only known once it has been tried on
  the phone. `adb logcat -s HomeSafeHealth` says what was read, without the readings.
- Recording a run has never been tried on a phone outdoors: it is tested against made-up
  positions. `adb logcat -s HomeSafeRun` says when the GPS is followed, without positions.
- A run recorded here has no live heart rate and no cadence or climb: the heart comes from the
  band by way of Health Connect after it syncs. The live heart rate on a
  workout is the Bluetooth sensor's, above.
- Without the history permission Health Connect only gives the thirty days before the app was
  first let in, and everything since.
- Runs are not in the log: they aren't on History's calendar and aren't in [a copy of the log](#moving-the-log).
  One recorded in the app does [go to the server](#on-the-server) once it is finished, positions
  and all, and so shows on every device. One read from the band reaches them [as a copy](#on-another-device),
  as it stood when the phone last had the app open.
- The other devices have **never been shown a real phone's readings**: the way there is tested
  against fakes and the real relay with made-up numbers, for as long as the Health Connect reader
  itself hasn't been tried.

## Bringing notes in

**Lifts → Bring in notes**, or share a note to PercySafe from a notes app (Android: the share
sheet's *Import workout notes*). The page shows what it reads as it is typed, and saves nothing
until Import is pressed. Importing the same note twice adds nothing twice, and an exercise that
has been edited in the app is left as it is.

`NotesParser` takes notes as they are really kept:

| Written | Read as |
|---|---|
| `- 290lbs - 12 reps` | 290 lb × 12 |
| `- 44lbs x 2 - 20 reps` | a pair of 44 lb dumbbells × 20 |
| `- 4 plates + 25lbs - 13 reps` | (4 × 45 + 25) × 2 = 410 lb, shown as "4 plates + 25" |
| `- 14 - 29 reps` | pin 14 × 29 |
| `- 29 reps - 55 lbs` | 55 lb × 29 |
| `- 15 reps`, or just `15` | bodyweight × 15 |
| `- 30lbs - 11 reps - bodyweight 175lb` | bodyweight + 30 lb × 11, at 175 lb |
| `- 230lbs - 8 pause full rom` | 230 lb × 8, with the remark kept |
| `- 110lbs -` | a rung not yet done (it sets the usual jump, and is not a set) |
| `25 all time` / `19 recently` | a benchmark of 25, and 19 stamped with today as where things stand now |
| `Lat pulldown - 225lbs 4 reps` | a whole set on one line |
| `Tris`, `Legs`, `Chest` on a line alone | the shelf for what follows |
| `Philly Sept 2021` | the date for what follows (the middle of that month) |
| `Other machine`, under an exercise | that exercise, on the other machine |

A line it can make nothing of is listed on the page instead of guessed at. `ExerciseClassifier`
fills in the rest of an exercise from its name (what it is done on, which muscles it works, how
long to rest). A note pasted without its title has no heading to say which shelf it is for, so
each exercise is placed by its own name; the chips under the text box say it outright. Where
the guess is wrong, the pencil on an exercise (in a workout, or on its page) moves it to another
shelf and sets the muscle it is mainly for. With no heading, an exercise the app already has
under that name is taken to be the same one wherever it has been filed since, so importing
again never makes a second copy of something that was moved.

## On the server

The log lives on the home server, so every device signed in with the same Frigate login has the
same one: the phone, another phone, the iPad, the Mac, the debug build beside the release one.
Each device also keeps a full copy of its own, which is what the app always reads and writes. So
a set logged with no signal is saved at once and goes when it can, and the app still opens from
the sign-in screen with nothing signed in. The foot of the Lifts tab says where things stand.

| Goes to the server | Stays on the device |
|---|---|
| Exercises, sets, workouts, phases, weigh-ins | The heart-rate sensor chosen (it is this device's radio talking to a band) |
| The numbers the zones are worked out from, and each workout's time in zone | Which figure is drawn (`FitnessPreferencesRepository`) |
| Runs recorded in the app, once finished, with their positions | |

A run being recorded stays here until it is finished. On a device with no health store, a run
that came from the server still has its door on Today, and takes the band's heart from
[the phone's copy](#on-another-device) where there is one.

What is read from Health Connect also reaches the server, but it isn't part of the log and doesn't
go this way: [it is a copy that is replaced whole](#on-another-device).

**How it stays in step** (`FitnessLogSyncImpl`, and `fitness_sync` in `relay/relay.py`). While the
log is on screen, a pass runs at once, two seconds after each change here, and every thirty
seconds to hear of changes elsewhere (every two minutes while only the drawer's card is up); one
more goes as it leaves the screen. A pass compares the
log as it stands with what the server last had (`FitnessSyncDao`), sends the difference, and writes
in what has changed elsewhere since the place it last got to. Nothing is recorded when a change is
made, so nothing that changes the log can forget to, and a pass killed at any point just happens
again: what was sent and not noted is sent again, and the server takes that as no news.

- **The last device to tell the server wins**, for a row changed in two places. A row is one set
  or one exercise, so this takes the same set edited on two devices between passes. A row changed
  here while an answer was on its way stays as it is, and goes next.
- **A deleted row stays on the server as a tombstone**, so a device that was away hears of it.
- **Ids don't collide.** A new row's id starts from the time with twelve random bits beneath it
  (`FitnessIdFloor`), where it used to be the next number up, which two devices apart would each
  have taken. Behind an id from a clock running ahead, it goes a random step past that instead.
  Ids still rise, so sets logged in one second keep their order.
- **The server's rows are kept as a format of their own** (`FitnessSyncRows`), not the database's
  column names, since they outlive any one version of the app.

**Bringing a log to the server for the first time.** Nothing needs doing: a pass that finds no
record of this server hears its whole log and brings the two together. With nothing there yet,
the device's rows go up as they are. With something there (a second install that had its own
log), that install's ids mean nothing to the server, so it is treated as [a copy of a
log](#moving-the-log) brought into the server's: what is there stands, what only this device had
is added under new ids, and what is the same set twice is one set. Two consequences:

- That happens to a device with a workout in progress only if the server has that same workout,
  with the same id, focus and start. If not, the pass waits for the workout to close, because its
  id is about to change.
- Two devices doing this at once can't overwrite each other, though both found the server empty
  and each has its own set 1. Rows sent from a place of 0 to a log that has rows by then aren't
  saved (`reset`), and that device fits itself in around them first.
- As with a copy, something deleted from the log before this device first came along comes back
  if this device still has it.

**What it won't do.**

- It won't take an emptied database for a deleted log. The app's database is thrown away when a
  migration has no path; the log's rows then all go at once, which a person deleting them doesn't
  do. If at least twenty rows have gone and none are left, the device starts over from the server.
- It won't mix logs. Each request says whose log the device believes it has, and the relay saves
  nothing if that isn't who is signed in. If someone else signs in, a log that is all on the server
  makes way for theirs; one with changes the server hasn't got, or a run still being recorded, stays
  here, nothing is sent, and the Lifts tab says so, until the owner signs back in. The hand-over is
  noted before the log is emptied, so being killed part-way carries on rather than looking like
  deletions.
- If the relay's database is restored from before what a device has heard of, it says so (`reset`).
  The device has heard of everything that copy holds, so it takes what's there as the last thing
  agreed and sends the difference, which puts back what was lost, edits and deletions included. Two
  devices doing that go by the last to tell the server. A device that hadn't heard the restored
  database's newest rows when another put them back can miss those, until they next change.

**Whose log it is.** The relay files a log under `owner`, which is the Frigate login today and only
`fitness_owner` in `relay/relay.py` decides. Everything else, in the relay and in the app, treats
it as an opaque name. So profiles under one login need `fitness_owner` to return the profile
instead, and the app to say which one it is; the hand-over above already covers changing who it is
on a device. Nothing in the rows would have to move for that, as long as today's log is given
to whichever profile is its owner.

The rows sit in the relay's database (`fitness_rows`), which is copied every night with the rest of
it. `relay/test_relay.py`'s `FitnessSyncTest` holds the relay to this and
`FitnessLogSyncImplTest` holds several installs to it, against a fake relay that behaves the same.

## Moving the log

The server is how the log gets to another device. This is for when it can't be: a log going
somewhere that isn't signed in to your server, or kept as a file. The log is carried across as text.

**Lifts → Send a copy of your log** (Android) opens the share sheet on the whole log. Choosing
the other install there (its *Import workout notes*) opens its import page, the door notes come
in by, which sees that this is a copy and not notes and shows what it would add: a count each
of new exercises, sets, workouts, phases and weigh-ins. Nothing is saved until Import is
pressed. The same text can be sent anywhere else text goes (a file in Drive, a note) and pasted
into **Bring in notes** later, on any platform.

What a copy brings (`LogCopies.merge`):

- **Only what isn't there yet.** A set is the same set when its exercise, weight, reps and time
  are; a workout when its focus and its start are; a phase when its kind and its start are; a
  weigh-in when it is the same day's. So the same copy brought in twice adds nothing twice, and
  a copy brought into a log already in use leaves what was there.
- **Ids are the receiving log's own.** The copy's workouts get new ones, and their sets and
  heart summaries follow them.
- **Exercises are set up the way the copy has them** (shelf, rep band, jump, rest, note), since
  the copy is the log as its owner last arranged it.
- **Heart-rate settings fill in what is missing** and leave what is there: the zones' numbers,
  and the sensor that was chosen.

A copy is written to the database as one transaction (`FitnessDao.writeMerge`), so one cut off
part-way leaves nothing of itself behind; and every write to the log takes the repository's one
lock, so the copy that is sent is the log at one moment.

The text (`LogCopyText`) is JSON that opens with `"percysafeTrainingLog": 1`, the format's
version. A set is written inside its exercise under one-letter names, about thirty characters
each, because the whole of it has to fit in what one Android app can hand another
(`FitnessShares.MAX_LENGTH`, 200,000 characters): a log of a few hundred sets comes to about a
tenth of that. Enums travel by name and fall back as they do from the database. A log
too long for that isn't offered to the share sheet at all, and the Lifts tab says it couldn't be
sent, since it would otherwise look sent and arrive as nothing. Text
that says it is a copy but can't be read (cut short, or from a later format) is said to be
unreadable, and is never read as notes.

## How it's drawn

Four runtime shaders (`fitness/ui/shader/FitnessShaders.kt`), AGSL on Android and the same source
as a Skia runtime effect elsewhere:

1. **Forge**: the glow behind every screen. Noise warped through itself so it rolls upward like
   heat off coals, with sparks. It takes the colours of what is on screen (the phase's, or the
   workout's while one is open) and burns harder during a workout.
2. **Fibre**: a workout's door. Muscle fibre running slantwise in the workout's two colours, with
   a wave of contraction travelling down it, quicker on the door that is up next.
3. **Ring**: a gauge filled clockwise in running plasma, with a bead at its head. The rest timer
   and the "of your best" gauge.
4. **Burst**: a record going off. A flash, a ring of force, rays and sparks, once.

Where a shader can't compile, each has a plain gradient that says the same. The rest is Compose:
the ladder's bars rising in turn with the target rung outlined and breathing, the body lighting up
muscle by muscle, the numbers in the logger rolling to their new value.

## The figure on an exercise

Every exercise uses one of twenty-four movements. `MovementClassifier` reads the `MovementKind`
from its name, shelf and muscle. Hack and goblet squats share the squat figure. Lunges and
split squats use a stationary dumbbell lunge with the front leg highlighted.
Each workout row shows a still of the hard end of the rep, with today's set count on its
corner. The open card and the exercise page loop the rep and name the muscles that do the
lift and the ones that help it.

There are three figures to choose between, under **Settings → Exercise figures** or with the
chips under the figure on an exercise's page (the same choice, kept in the same place):

| Figure | What it is |
|---|---|
| **True 3D** (the default) | A modelled lifter rendered ahead of time (`tools/movement-render`): a rep as twenty-five frames, each faded into the next as the rep moves so that it runs smoothly, with the working muscles laid over it in their roles' colours, brighter as the rep nears its hard end |
| **Stone** | The jointed rig (`ui/movement/MovementRig.kt`) drawn live as a figure of pale stone |
| **Forged study** | The same rig as an anatomy study in dark iron, each working head gauged |

The rendered frames are packed per movement under `composeResources/files/movement/<kind>/`:
`body.webp` and `muscle.webp` (five-by-five sheets of the rep, the second holding prime movers,
synergists and stabilizers in its red, green and blue), `badge.webp` (the still) and
`anchors.json` (where each working head is, frame by frame, for the names). A badge is small
and all of them are kept once read; the two sheets are some twenty megabytes decoded, so only a
figure drawn large holds them, one movement's at a time, and lets them go when it leaves the
screen (`MovementPictures`).

The lifter in those frames is Blender Studio's realistic male, a sculpted body from its Human
Base Meshes bundle (CC0, so the renders carry no licence of their own). The model's file is too
large for the repository: `tools/movement-render/sculpted.py` says where to get it, gives it a
skeleton and skins it, and without the file the renderer falls back to a MakeHuman body. The
forty-nine muscle heads are laid on its skin by the body's own landmarks
(`tools/movement-render/muscles.py`), so the same map follows either body.

On the sculpt, `shoulder_weights` follows the connected skin up from the elbows to separate
each arm from the nearby ribs. The collarbone carries the upper chest. A corrective shape on
each side lifts the underarm fold and rounds the deltoid as the upper arm swings away from
rest. The correction follows the bone relative to its parent, so new poses get it automatically
and leaning the torso or twisting the arm in place doesn't trigger it. Contact checks and
muscle labels sample the same deformed surface as the render.

For each frame, the renderer traces the camera's view of each muscle against the posed body
and equipment. It picks a visible point within the muscle highlight, favouring points that
stay visible in nearby frames. The name stays in place throughout the rep. If a limb or pad
covers the target, the line can point to the same muscle on the other working side. If both
are hidden, the line and dot fade out and the name dims until the muscle comes back into view.

All three figures route their lines together on each draw. A line can bend around another
muscle's dot when the targets change order. The labels stay in their rows. If two targets
coincide and the lines cannot be separated, the figure keeps both names and draws a single
connector to the shared point. `MuscleLeaderTest` checks the packed reps and transitions at
several figure and label widths.

**Every exercise has a figure.** All twenty-four movements have their frames packed
(`MovementPicturesTest` holds the folder to that); one whose frames can't be read all the same
is drawn as the forged study instead. The rig performs a kind with its movement of the
same name (`Movement`); a kind it has none for is performed by the nearest it has
(`MovementCatalog.standIn`, a figure doing the wrong lift, there only so that a kind added
before the rig has learnt it is never left without a figure).

### A new exercise, and a new movement

An exercise added in the app (by name, or from notes) needs nothing done for it: `MovementClassifier`
reads its movement from its name, and a name that says no more than its shelf gets that shelf's
plainest movement (anything filed under legs that isn't recognised is a squat). So it always has
a figure, though for an exercise unlike any of the twenty-four it is the nearest one, doing
something else. Where that is so the screens say it: when nothing in the name says which movement
it is (`MovementMatch.named` is false, the movement having come from the shelf or the muscle
alone), a line under the large figure reads "Nearest figure: Squat" (`NearestFigureNote`). That
line is the list of exercises still wanting a movement of their own, or a clearer name.

A movement of its own is four things, and the tests name whichever is still missing:

1. **The kind.** An entry in `MovementKind` with its name (`fitness_movement_…` in
   `strings_fitness_movement.xml`), and the words that mean it in `MovementClassifier`
   (`MovementClassifierTest`).
2. **The rig**, for the stone figure and the forged study: an entry of the same name in
   `Movement` (`MovementRig.kt`: the pose at each end of the rep, and what it is done on) and
   which heads work in it (`MovementAnatomy.kt`). `MovementCatalogTest` fails until it is there.
3. **The frames**, for True 3D, which are rendered on a Mac with Blender and the model:
   - In `tools/movement-render/lifts.py`, register the pose function, equipment builder and
     cameras in `LIFTS`. The batch renderer discovers every view here. The first camera is the
     one `pack.py` ships.
   - Reuse `stand`, `sit`, `hold_bar`, `hang` and `rest_hands` for common poses. For a split
     stance, `pose.plant` solves one leg at a time. Give it the ball of the foot in rig space,
     the direction the knee bends and the heel angle in degrees. See `lunge` for a fixed
     front foot and a rear heel that rises without sliding the toes. On the side-view rig,
     specify `Movement.rearToe` and each pose's `rearHeel` for the same pivot.
   - For a raise, `dumbbell_raise` takes the plane in degrees (0 sideways, 90 forward), top
     angle from hanging, trunk lean at both ends and reach as a fraction of arm length.
     `raise_arm` poses one side independently. `until_clear` checks the weights against the
     posed skin, the same surface the label anchors follow.
   - In `muscles.py`, add the muscle roles to `WORK`. Set `WORKING_SIDE` for a unilateral lift
     so the overlay and callouts follow the same side. Leave it out for both sides.
4. Nothing to write for the names: the heads are already named, unless the movement works one
   that none before it did.

From the repository root, check the rig, inspect a few frames and pack just the movement
being worked on. The rig tests run with the skeleton alone. With the Blender Studio mesh
installed they also check rib movement and independent shoulder deformation on the sculpt.
Rendering needs the mesh described in `sculpted.py` or the MakeHuman add-on.
`MovementPicturesTest` checks the packed files.

```bash
tools=tools/movement-render
out="$PWD/build/lift-review"
blender -b --factory-startup --python-exit-code 1 -P "$tools/test_pose.py"
blender -b --python-exit-code 1 -P "$tools/clip.py" -- lunge
"$tools/frames.sh" "$out" lunge front 0 12 24
"$tools/render.sh" "$out" lunge:front
blender -b --python-exit-code 1 -P "$tools/pack.py" -- "$out" "$PWD/resources/src/commonMain/composeResources/files/movement"
```

To update just the targets for an existing render, run `"$tools/render.sh" "$out" lunge:front:labels`
and repeat the packing step. Use the original render directory with its crop (`cut.json`) and
`muscle.webp` before packing adds the glow. Render the frames again if the pose, model,
equipment or camera changed.

## How it's built

- `fitness/domain`: `FitnessLogSync.kt` (where the log stands with the server, and what a new id begins from), the models, `Strength`, `Progression`, `Volume`, `NotesParser`, `NotesImport`,
  `ExerciseClassifier`, `LogCopy.kt` (a copy of the log, as text and merged into another); and for
  the heart rate `HeartRate.kt` (zones, the measurement's bytes,
  settling into a zone, time in zone) and `HeartRateSensor.kt` (the sensor's states and the two
  interfaces below). Pure Kotlin.
- `fitness/data`: `FitnessRepositoryImpl` over `FitnessDao` (eight tables in the app's Room
  database: five from schema 19, the heart-rate settings and each workout's time in zone from
  schema 20, and the app's preferences from schema 22; `data/FitnessEntities.kt`).
  `FitnessLogSyncImpl` keeps it [in step with the server](#on-the-server), through `FitnessRelayApi`,
  with what was last agreed kept beside the recorded runs (`fitness_runs.db`, version 2).
  The preferences (`FitnessPreferencesRepository`: which figure is drawn) are this install's own,
  and no part of the log or of a copy of it.
- The heart-rate sensor is in two halves. `HeartRateLink` is the platform's radio and carries
  only bytes (`createHeartRateLink`; Android scans for the Heart Rate Service and holds a GATT
  link, the others are stubs). `HeartRateMonitorImpl` is everything else, in common code: which
  advertisement is the chosen sensor, reading the measurement, and trying again when a link
  drops, goes quiet or never comes up. So all of that is tested against a fake radio.
- The health store is in two halves the same way. `HealthSource` is the platform's and only
  hands records over (`createHealthSource`; Android reads Health Connect, and the others have none,
  so `AppGraph` gives them `RelayHealthSource` and [the phone's copy](#on-another-device)).
  What they mean is common code: `Body.kt` (`SleepNights`, `ReadinessScore`, `BodyBoards`) and
  `Runs.kt` (a run's pace, the weeks, splits, the heart in zones). `HealthViewModel` sits beside
  `FitnessViewModel`, scoped to the activity, and reads when the fitness app or the drawer comes on
  screen: the drawer's card shows today's readiness beside the workout that is up next.
- `fitness/FitnessBoard.kt`: `FitnessBoardBuilder` works every screen's state out of the whole
  log in one pass, the history's sessions included. The log is a few thousand rows at most, so it is simply rebuilt when it changes.
- `fitness/FitnessViewModel.kt`: scoped to the activity and shared with the drawer's card. It
  follows the log once the drawer or the app has been on screen (or from the start, with a workout
  left in progress), and holds the record flash and the import draft. The rest timer is the
  process's (`fitness/live/LiveWorkouts`), which the view model hands the workout to for the
  [surfaces outside the app](#outside-the-app); `LiveWorkoutPresenter` passes it on to the
  platform's `LiveWorkoutSurface`. The heart rate is a second state beside
  the first (`heart`), since it alone changes every second.
- `fitness/ui`: the screens. `FitnessAppContent` is the whole app from one state, for previews
  (`scripts/render-ui-previews.sh` (Layoutlib; see docs/ui-previews.md)) and UI tests. `BodyUi.kt` is Today's
  body card, `RunsUi.kt` the runs; `HealthFixtures` is a made-up health store to draw them from.
- `fitness/ui/movement`: the figures. `ExerciseFigure` is the one the screens use, a
  `MovementKind` drawn in a `FigureStyle` as a badge or large; behind it, the rendered frames
  (`MovementSheets.kt`), the rig and its two looks, the map from one to the other
  (`MovementCatalog`), and the heads' names (`HeadLabels.kt`).

## Tests

- `commonTest/.../fitness/domain`: the parser against notes with every quirk above, the import
  plan, records, the progression table, volume, the bodyweight trend, and `LogCopyTest` (a copy
  as text and back, and what it adds to an empty log, the same log and one in use).
- `commonTest/.../fitness`: `FitnessBoardBuilderTest`, and `FitnessViewModelTest` over the real
  repository and an in-memory DAO; `ui/FitnessFormatTest` for how a month, a day, a time and a
  workout's length are written. `jvmTest/.../FitnessLogCopyDatabaseTest` deletes a workout
  through a real SQLite file, and checks that one whose deletion fails part-way is left whole.
- The server: `data/FitnessLogSyncImplTest` (several installs and one relay: a log's first pass,
  changes each way, deletions, ids that don't collide, pages and batches, a wiped database, a lost
  server, and someone else signing in), `relay/test_relay.py`'s `FitnessSyncTest`, and
  `androidDeviceTest/.../FitnessSyncMigrationTest` (`fitness_runs.db` from version 1 to 2 on a real
  SQLite file, with the runs still in it).
- Heart rate: `HeartRateTest` (zones, the measurement's bytes, settling, time in zone),
  `HeartRateMonitorImplTest` (the connection's whole life against a fake radio, on virtual time),
  `FitnessHeartViewModelTest`, and `jvmTest/.../FitnessHeartMigrationTest`, which takes a real
  SQLite file from schema 19 to 20 and checks the training log is still in it. The Android radio
  itself (`HeartRateLink.android.kt`) has no test: it needs a band.
- The body and runs: `domain/BodyTest` (nights out of sleep sessions, each part of the readiness
  score and the score, Today's board) and `domain/RunsTest` (pace, the weeks, splits, the heart
  in zones), `HealthViewModelTest` over a fake store (what is asked of the user, what is read
  and when, a read that fails, a run opened, what goes to the server, and a phone's readings shown
  on a device with no store), `data/HealthUploaderTest` (what is sent and when, tracks and their
  fingerprints, reading it back), `data/HealthRelayApiImplTest` (what is said to the relay and heard
  back), `FitnessHealthTest` in `relay/test_relay.py`, and `uiTest/.../FitnessHealthUiTest`. The Android
  reader itself (`HealthSource.android.kt`) has no test: it needs a phone with Health Connect.
- The figures: `MovementClassifierTest` (every exercise is a movement), `MovementCatalogTest`
  (every movement has a rig figure; the anchors' reader), `FitnessPreferencesRepositoryImplTest`,
  `jvmTest/.../FitnessFigureMigrationTest` (schema 21 to 22 on a real SQLite file), and
  `jvmTest/.../MovementPicturesTest`, which reads every packed movement's files the way the app
  does, so that the renderer and the app can't drift apart unnoticed.
- Outside the app: `live/LiveWorkoutTest` (what is in hand and what is next, the heart, the phases, and
  every line's words), `live/LiveWorkoutsTest` (one rest for every surface, and the presenter:
  shown, ended, a stale rest let go, a stale workout taken off), `navigation/FitnessDeepLinkTest`
  in `:shared`, and in `FitnessHeartViewModelTest` the sensor kept linked with the app away where
  the app is kept running. The platforms' own halves (the notification and its service, the Live
  Activity, the Mac's window) have no test: the Live Activity and the island have previews.
- `uiTest/.../FitnessAppUiTest`: the screens through their test tags.
- `jvmTest/.../FitnessShadersCompileTest` and `androidDeviceTest/.../FitnessShadersTest`: every
  shader compiles, on Skia and on a device's AGSL compiler.
