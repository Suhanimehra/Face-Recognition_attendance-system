'use strict';
const main = document.querySelector('main');
const camera = document.querySelector('#camera');
const status = document.querySelector('#status');
const capture = document.querySelector('#capture');
const images = [];
const sessionChoice = document.querySelector('#session-choice');
sessionChoice?.addEventListener('change', () => { main.dataset.session = sessionChoice.value; });
let stream;
const stop = () => stream?.getTracks().forEach(track => track.stop());
window.addEventListener('pagehide', stop);
document.querySelector('#start').addEventListener('click', async () => {
  try {
    stop();
    stream = await navigator.mediaDevices.getUserMedia({
    video: {
        width: { ideal: 1280 },
        height: { ideal: 720 },
        facingMode: "user"
    },
    audio: false
});    
    camera.srcObject = stream;
    await camera.play();
    capture.disabled = false;
    status.textContent = 'Camera ready.';
  } catch { status.textContent = 'Camera unavailable. Use localhost or HTTPS and allow permission.'; }
});
async function records() {
  const list = document.querySelector('#records');
  if (!list) return;
  const response = await fetch('/get_attendance');
  if (!response.ok) throw Error('Could not load attendance records.');
  list.replaceChildren(...(await response.json()).map(row => {
    const item = document.createElement('li');
    item.textContent = `${row.Session || 'Attendance'} — ${row.Status || 'present'}${row.Time ? ' · ' + row.Time : ''}`;
    return item;
  }));
}
capture.addEventListener('click', async () => {
  capture.disabled = true;
  try {
    if (!camera.videoWidth) throw Error('Camera not ready.');
    const canvas = document.createElement('canvas');
    canvas.width = Math.min(camera.videoWidth, 1280);
    canvas.height = Math.round(canvas.width * camera.videoHeight / camera.videoWidth);
    canvas.getContext('2d').drawImage(camera, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.9));
    if (!blob) throw Error('Capture failed.');
    const form = new FormData();
    const enroll = main.dataset.mode === 'enroll';
    if (enroll) {
      images.push(blob);
      if (images.length < 3) { status.textContent = `${images.length}/3 captured`; return; }
      images.forEach(image => form.append('images', image, 'face.jpg'));
    } else {
      if (!main.dataset.session) throw Error('No active session. Refresh the page.');
      form.append('session_id', main.dataset.session);
      form.append('image', blob, 'face.jpg');
    }
    const response = await fetch(enroll ? '/save_image' : '/mark_attendance', {
      method: 'POST', headers: {'X-CSRF-Token': main.dataset.csrf}, body: form
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || (typeof result.detail === 'string' ? result.detail : 'Request failed.'));
    if (enroll) { stop(); location.assign('/attendance'); return; }
    status.textContent = result.created ? 'Attendance recorded.' : 'Already marked for this session.';
    await records();
  } catch (error) { images.length = 0; status.textContent = error.message; }
  finally { capture.disabled = false; }
});
records().catch(() => { const list = document.querySelector('#records'); if (list) list.textContent = 'Unable to load records. Refresh to retry.'; });
