# Copy and export lyrics in PhotoScore Lyrics

[English README](README.en.md) · [简体中文使用指南](USAGE.md)

Choose **English** from **界面语言 / Language**, then reopen the editor to apply the change.

## Copy across voices

Use this when two voices sing the same words and the printed score shows lyrics under only one voice. The editor matches the measure and beat and checks the duration covered by each syllable.

1. Open your lyric project and select the **Verse** you want to copy. Check that the source lyrics are attached to notes. Review any entries marked **Needs review**, then click **Apply**.
2. Click **Copy Across Voices…**. The first time, select **the MusicXML exported by PhotoScore from the same OPT score**. For example, if the lyric project references `choir.opt`, open that file in PhotoScore and use its MusicXML export command.
3. Select the **Source staff and voice** and **Target staff and voice**. By default, the editor copies the selected source voice from every system on the current page. Select **Copy lyrics from the source voice on all pages** to copy across the score. Both scopes copy the current verse.
4. Review the number of lyrics ready to copy and any conflicts. Confirm, check the target staff, and choose **Save Project…** or **Save OPT Copy…**.

For example, the source voice might sing “春” on a quarter note and the target voice might sing it on two eighth notes starting on the same beat. The editor attaches the text to the first eighth note and records an extension through the second. If the target starts on a different beat, covers a different duration, or already has lyrics, review that entry manually.

## Save an OPT copy

1. Select verse 1. Use the **Needs review** and **Unassigned** filters to find lyrics that still need attention.
2. Click **Save OPT Copy…** and choose a new `.opt` filename. The editor writes attached lyrics in verse 1 that are ready for export. If entries still need review or attachment, it shows the counts before saving. Continue to skip those entries for this export.
3. Open the OPT copy in PhotoScore. To bring the result into a notation application, export MusicXML from that copy.

The lyric project (`.lyrics.json`) keeps the other verses and lyric extensions.

## Review Japanese lyrics

The editor marks a Japanese lyric as **Auto-attached** when it finds a unique note and OCR confidence reaches 75%. When several kana share one OCR box, it estimates the position of each character and retains the original confidence score. The threshold for Chinese and English is 83%. If several nearby notes are equally plausible, the lyric remains **Unassigned**.

To update a previous scan, choose **Keep and fill gaps**. If a new scan recognizes the same text on the same note and meets the threshold, an entry marked **Needs review** becomes **Auto-attached**. The editor preserves manual edits, additions, and deletions. Choose **Replace with new scan** to rescan the entire selected area.
