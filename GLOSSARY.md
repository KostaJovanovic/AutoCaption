# AutoCaption

Turns the speech in a video into an editable, speaker-labelled transcript, and from it into captions for text files, burned-in video, or an After Effects comp.

## Language

### The transcript

**Transcript**:
Everything heard in one video: its **Lines**, **Speakers** and pending **Suggestions**. One per video, kept next to the video.
_Avoid_: Project, document, session

**Earlier transcript**:
A **Transcript** that was replaced by a newer one of the same video, kept next to the video so it can be restored. The newest ten are kept.
_Avoid_: Backup, version, snapshot

**Line**:
A sentence-sized stretch of the **Transcript** spoken by one **Speaker**; the unit the user reads, plays, edits, splits and merges.
_Avoid_: Segment, sentence, paragraph

**Word**:
One spoken word in a **Line**, with its own start and end time and a measure of how sure the recognition was.
_Avoid_: Token

**Unsure word**:
A **Word** the recognition was not confident about, shown at one of two strengths (unsure, very unsure) until the user edits or confirms it.
_Avoid_: Low-confidence word, error

**Marked line**:
A **Line** that contains at least one very **Unsure word**.
_Avoid_: Flagged line, garbled line

**As heard**:
The original text of a **Line** before any edit or accepted **Suggestion**, kept so changes can be compared and undone.
_Avoid_: Raw text, original

**Hint**:
Names and terms the user types before transcribing so the recognition spells them right.
_Avoid_: Prompt, vocabulary

### Speakers

**Speaker**:
One distinct voice in the video. Starts as a number (Speaker 1, Speaker 2) and gets a name from the user or from an accepted **Suggestion**.
_Avoid_: Voice, person, participant

### Tidy-up

**Tidy-up**:
An optional pass by a second, text-only model over the **Transcript** that produces **Suggestions** and never changes text on its own.
_Avoid_: Cleanup, correction pass, AI pass

**Suggestion**:
A proposed change from the **Tidy-up**: new wording for a **Line**, or a name or gender for a **Speaker** together with the quote it is based on. It waits until the user accepts or rejects it.
_Avoid_: Fix, correction, proposal

### Output

**Caption**:
The text on screen at one moment: at most two rows of limited length, a few seconds long. **Captions** are cut automatically from **Lines** and never edited directly.
_Avoid_: Subtitle, cue, line

**Caption style**:
How **Captions** look when placed in a video editing program: font, size, colours, outline, background, position. Saved under a name so it can be reused.
_Avoid_: Theme, preset, look

**Subtitled copy**:
A copy of the video with the **Captions** added as a subtitle track the viewer can switch on and off; the original video is never changed.
_Avoid_: Burned-in video, baked video, hardsub

**Preview copy**:
A small copy of a video or audio file, made only when the app's player cannot play the original, and used only for playback in the editor.
_Avoid_: Proxy, transcode, converted file

**Editor panel**:
A panel inside a video editing program (After Effects first, later Premiere Pro and DaVinci Resolve) that sends a video to AutoCaption and places the finished **Captions** back in the edit.
_Avoid_: Plugin, extension, integration

**Output style**:
One of the ways to export a **Transcript**: plain text, one paragraph per **Speaker** turn, the same with timestamps, or SRT.
_Avoid_: Format, template
