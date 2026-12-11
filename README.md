# James Irwin — Senior Systems Engineer

A static personal portfolio for prospective employers, built from the original JimzPage space-themed template. It uses plain HTML, CSS, and JavaScript and requires no build process or third-party runtime dependencies.

## Preview locally

Serve this directory with any static HTTP server. For example, if Python is installed:

```sh
python -m http.server 8000
```

Open `http://localhost:8000` in a browser.

## Files and content

- `index.html`: professional introduction, project descriptions, expandable technical projects, and contact details.
- `styles.css`: responsive layouts, original space-theme styling, and reduced-motion support.
- `script.js`: project image viewer with Previous/Next controls, keyboard navigation, Escape to close, and focus restoration.
- `assets/earth-horizon.webp`: background from the original template.
- `assets/projects/`: optimized project photographs and screenshots. The current portrait is `james-irwin-portrait-glasses.webp`, with black rectangular glasses matching the commercial, a subtle smile, a cleaned-up workspace, and code on the monitor. Earlier versions are retained as `james-irwin-portrait.webp` and `me2.webp`.

The featured observatory photograph uses `assets/projects/obs2-edited.png`, edited to remove the dome's algae streaks, stand the loose roof pipe upright, and remove the background chimney. The original `obs2.webp` is retained.

## Professional video and résumé

- `assets/professional/james-irwin-introduction.mp4`: the supplied introduction video, displayed in a portrait player with native playback controls and a separate direct link. The player stays visible; it does not autoplay and uses `preload="none"`. The supplied `introduction-poster.png` remains visible until playback starts and is restored when playback ends or the page is revisited. The MP4 contains H.264 video and AAC audio with its metadata before the media data for progressive playback. No separate caption file was supplied.
- `assets/professional/james-irwin-resume-2026-12-05.docx`: the latest supplied Word résumé, available to download from the expanded résumé section, with the company spelling corrected to ENDEVIS. The download URL is versioned when the file changes so visitors receive the latest copy.
- `.resume-document` in `index.html`: a readable HTML version of the latest supplied résumé, retaining all source paragraphs and their order with semantic headings/lists and working website, phone, and email links. Dates are wrapped in `.resume-date`; automatic phone/date detection is disabled, with a scoped fallback to neutralize links inserted into dates by mobile browsers. The explicit contact phone link remains callable. When replacing the Word file, update this HTML to match.

Both media files live under `assets/`, so the existing VPS updater copies them along with the rest of the site.

The résumé and technical project disclosures start collapsed. They also reset to collapsed when returning with the browser's Back/Forward controls. The video player remains visible and starts paused.

Avionic Apps and PeopleQuest are presented as historical projects with products offline. The mining project describes historical Ethereum rigs and almost 200 GB of combined GPU memory.

## Publishing

Private maintenance and visitor traffic dashboards are available as a separate
Python service. See [admin_dashboard/README.md](admin_dashboard/README.md) for
PuTTY installation and operational details. The public portfolio still requires
no Python runtime or build step.

The site can be hosted directly from these files with no build step. This change is prepared as a pull request for owner review and publication; it adds no deployment workflow.
