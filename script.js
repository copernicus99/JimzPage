const viewer = document.querySelector('#image-viewer');
const image = document.querySelector('#viewer-image');
const caption = document.querySelector('#viewer-caption');
const title = document.querySelector('#viewer-title');
const triggers = [...document.querySelectorAll('[data-image]')];
let collection = [];
let position = 0;
let opener;
const introductionVideo = document.querySelector('.intro-video video');

function restoreVideoPoster() {
  // load() restores the poster, rather than leaving the final video frame visible.
  introductionVideo.load();
}

introductionVideo.addEventListener('ended', restoreVideoPoster);

function showImage(index) {
  position = (index + collection.length) % collection.length;
  const trigger = collection[position];
  image.src = trigger.dataset.image;
  image.alt = trigger.dataset.caption;
  caption.textContent = trigger.dataset.caption;
  title.textContent = `${trigger.dataset.group} · ${position + 1} of ${collection.length}`;
  document.querySelectorAll('[data-step]').forEach(button => {
    button.hidden = collection.length < 2;
  });
}

triggers.forEach(trigger => trigger.addEventListener('click', () => {
  opener = trigger;
  collection = triggers.filter(item => item.dataset.group === trigger.dataset.group);
  showImage(collection.indexOf(trigger));
  viewer.showModal();
  document.body.classList.add('viewer-open');
}));

document.querySelector('#close-viewer').addEventListener('click', () => viewer.close());
document.querySelectorAll('[data-step]').forEach(button => {
  button.addEventListener('click', () => showImage(position + Number(button.dataset.step)));
});
viewer.addEventListener('keydown', event => {
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault();
    showImage(position + (event.key === 'ArrowLeft' ? -1 : 1));
  }
});
viewer.addEventListener('click', event => {
  if (event.target !== viewer) return;
  const bounds = viewer.getBoundingClientRect();
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) viewer.close();
});
viewer.addEventListener('close', () => {
  document.body.classList.remove('viewer-open');
  image.removeAttribute('src');
  opener?.focus();
});

// Start each visit collapsed, including pages restored by the Back button.
function collapseSections() {
  document.querySelectorAll('details').forEach(section => {
    section.open = false;
  });
  restoreVideoPoster();
  if (viewer.open) viewer.close();
}

collapseSections();
window.addEventListener('pageshow', collapseSections);
