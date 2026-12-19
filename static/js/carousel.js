const track = document.querySelector('#tour-track');
const controls = document.querySelector('.tour-controls');
const [previous, next] = controls.querySelectorAll('button');
const cards = track.children;

function stepWidth() {
    return cards[1].offsetLeft - cards[0].offsetLeft;
}

function updateControls() {
    controls.hidden = cards.length < 2 || track.scrollWidth <= track.clientWidth + 1;
    if (controls.hidden) return;

    previous.disabled = track.scrollLeft <= 1;
    next.disabled = track.scrollLeft + track.clientWidth >= track.scrollWidth - 1;
}

previous.addEventListener('click', () => track.scrollBy({left: -stepWidth()}));
next.addEventListener('click', () => track.scrollBy({left: stepWidth()}));
track.addEventListener('scroll', updateControls, {passive: true});
new ResizeObserver(updateControls).observe(track);
updateControls();
