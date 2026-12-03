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
- `assets/projects/`: 31 optimized WebP images from the supplied photo archive. Filenames are lowercase; spaces are replaced with hyphens. The portrait is `me2.webp`. Image orientation is normalized and original image metadata is removed.

The featured observatory photograph uses `assets/projects/obs2-edited.png`, edited to remove the dome's algae streaks, stand the loose roof pipe upright, and remove the background chimney. The original `obs2.webp` is retained.

## Pending content

- **Video:** replace the `.video-placeholder` block with the finished introduction video and accessible playback controls/captions.
- **Résumé:** replace `.resume-content` with the revised résumé, including a success story for each role. Keep the native expandable `<details>` interaction; add a downloadable file when available.

Avionic Apps and PeopleQuest are presented as historical projects with products offline. The mining project describes historical Ethereum rigs and almost 200 GB of combined GPU memory.

## Publishing

The site can be hosted directly from these files with no build step. This change is prepared as a pull request for owner review and publication; it adds no deployment workflow.
