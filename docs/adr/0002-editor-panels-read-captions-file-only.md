# Editor panels read only video.captions.json

Every **Editor panel** (After Effects now, Premiere Pro and DaVinci Resolve later) reads one file that AutoCaption writes next to the video on each save: `video.captions.json`, holding the finished **Captions** (with their **Word** timings) and the chosen **Caption style**. No panel reads the **Transcript** file or cuts Captions itself. Cutting lives in one place (the app), so adding a panel for another program means writing only the part that places Captions, in that program's scripting language.

## Considered Options

- **Each panel reads the Transcript and cuts Captions itself**: rejected; the cutting rules would be rewritten in ExtendScript, Premiere's and Resolve's scripting languages and drift apart.
- **The app drives each program directly (pushing scripts in)**: rejected for After Effects because a docked panel with Transcribe and Add captions buttons is what the user works from, and it needs a file to read anyway.
