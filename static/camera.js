'use strict';
const main = document.querySelector('main');
const camera = document.querySelector('#camera');
const faceGuide = document.querySelector('.face-guide');
const status = document.querySelector('#status');
const start = document.querySelector('#start');
const capture = document.querySelector('#capture');
const pause = document.querySelector('#pause-camera');
const progress = document.querySelector('#sample-progress');
const sessionChoice = document.querySelector('#session-choice');
const enroll = main.dataset.mode === 'enroll';
const images = [];
let starting = false;
const mesh = document.querySelector('#face-mesh');
const countdown = document.querySelector('#capture-countdown');
let trackingTimer, tracker, anchor, stableSince, fallback = false, ready = false, lastVideoTime = -1, lastTrackedAt = 0;
function resetGuidance() {
  clearTimeout(trackingTimer); anchor = null; stableSince = 0; ready = false;
  countdown.hidden = true; mesh.getContext('2d').clearRect(0,0,mesh.width,mesh.height);
  faceGuide.classList.remove('tracking-ready'); capture.disabled = true;
}
function trackingUnavailable() {
  resetGuidance();
  status.textContent = 'Face tracking unavailable. Stop the camera and try again when connected.';
}
function guideCapture(run) {
  if (run !== generation || !stream || busy) return;
  if (fallback) { trackingUnavailable(); return; }
  try {
    if (camera.readyState >= 2 && camera.currentTime !== lastVideoTime) {
      lastVideoTime=camera.currentTime;
      const now=performance.now();
      if (now-lastTrackedAt>750) { anchor=null; stableSince=0; }
      lastTrackedAt=now;
      const region=faceGuideRegion(camera.videoWidth,camera.videoHeight,camera.getBoundingClientRect(),faceGuide.getBoundingClientRect());
      const result=assessFace(tracker.model.detectForVideo(camera,now).faceLandmarks,region,camera.videoWidth,camera.videoHeight);
      if (!result.points) { resetGuidance(); status.textContent=result.message; }
      else {
        drawFaceMesh(mesh,camera,result.points,tracker.edges);
        if (!stablePosition(anchor,result.position)) { anchor=result.position; stableSince=now; ready=false; capture.disabled=true; }
        const elapsed=now-stableSince;
        ready = elapsed >= 1000;
        capture.disabled = !ready;
        faceGuide.classList.toggle('tracking-ready', ready);
        countdown.hidden = true;
        status.textContent = ready ? (enroll ? 'Face ready. Select Capture now.' : 'Face ready. Select Verify now.') : 'Hold your face steady.';
      }
    }
  } catch { fallback=true; trackingUnavailable(); return; }
  if (performance.now()-lastTrackedAt>750) { resetGuidance(); status.textContent="Waiting for a fresh camera frame…"; }
  trackingTimer=setTimeout(()=>guideCapture(run),125);
}
let stream, busy = false, generation = 0, attempts = 0;
function stop() {
  generation++;
  starting=false;
  resetGuidance();
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  camera.srcObject = null;
  capture.disabled = true;
  pause.disabled = true;
  start.disabled = !enroll && !main.dataset.session;
}
function showProgress() {
  if (progress) { progress.value = images.length; progress.textContent = `${images.length}/3`; }
}
window.addEventListener('pagehide', stop);
document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
sessionChoice?.addEventListener('change', () => { stop(); main.dataset.session = sessionChoice.value; start.disabled = false; status.textContent = 'Enable camera for the selected session.'; });
pause.addEventListener('click', () => { stop(); status.textContent = 'Camera stopped. Enable to continue.'; });
start.addEventListener('click', async () => {
  stop();
  const run = generation;
  starting = true;
  start.disabled = true;
  attempts = 0;
  try {
    const next = await navigator.mediaDevices.getUserMedia({video:{width:{ideal:1280},height:{ideal:720},facingMode:'user'},audio:false});
    if (run !== generation) { next.getTracks().forEach(track => track.stop()); return; }
    stream = next;
    camera.srcObject = stream;
    await camera.play();
    if (run !== generation) return;
    pause.disabled = false;
    status.textContent = 'Loading live facial tracking…';
    fallback = false; lastVideoTime = -1; lastTrackedAt = 0;
    let timeout;
    try { const loaded = await Promise.race([loadFaceTracker(),new Promise((_,reject)=>{timeout=setTimeout(()=>reject(Error('Tracking load timeout')),12000);})]); if (run !== generation) return; tracker=loaded; }
    catch { if (run !== generation) return; fallback=true; }
    finally { clearTimeout(timeout); }
    if (run !== generation || !stream) return;
    guideCapture(run);
  } catch { if (run !== generation) return; stop(); status.textContent = 'Camera unavailable. Use localhost or HTTPS and allow permission.'; } finally { if (run === generation) starting = false; }
});
async function records() {
  const list = document.querySelector('#records');
  if (!list) return;
  const response = await fetch('/get_attendance');
  if (!response.ok) throw Error('Could not load attendance records.');
  list.replaceChildren(...(await response.json()).map(row => {
    const item = document.createElement('li');
    item.textContent = `${row.Session || 'Attendance'} — ${row.Status || 'present'}${row.Time ? ' · ' + new Date(row.Time).toLocaleString('en-IN', {timeZone:'Asia/Kolkata'}) + ' IST' : ''}`;
    return item;
  }));
}
async function send(path, form) {
  const response = await fetch(path, {method:'POST',headers:{'X-CSRF-Token':main.dataset.csrf},body:form});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = Error(result.error || result.detail || 'Request failed.');
    error.code = response.status;
    throw error;
  }
  return result;
}
async function tick() {
  if (!stream || !ready || busy || performance.now()-lastTrackedAt>750) return;
  // Revalidate the actual frame at the moment of the explicit click.
  try {
    const region=faceGuideRegion(camera.videoWidth,camera.videoHeight,camera.getBoundingClientRect(),faceGuide.getBoundingClientRect());
    const result=assessFace(tracker.model.detectForVideo(camera,performance.now()).faceLandmarks,region,camera.videoWidth,camera.videoHeight);
    if (!result.points || !stablePosition(anchor,result.position)) { resetGuidance(); status.textContent=result.message || "Hold your face steady."; guideCapture(generation); return; }
  } catch { fallback=true; trackingUnavailable(); return; }
  resetGuidance();
  busy = true;
  capture.disabled = true;
  const run = generation;
  let delay = 1000;
  try {
    if (!camera.videoWidth) throw Error('Camera not ready.');
    const canvas = captureFaceRegion(camera, faceGuide);
    const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/jpeg',0.85));
    if (!blob || blob.size > 512000) throw Error('Image too large or capture failed.');
    if (run !== generation) return;
    attempts++;
    const form = new FormData();
    form.append('image',blob,'face.jpg');
    status.textContent = enroll ? 'Checking sample quality…' : 'Verifying your face…';
    if (enroll) {
      await send('/capture/sample',form);
      if (run !== generation) return;
      images.push(blob);
      showProgress();
      if (images.length < 3) { status.textContent = `${images.length}/3 accepted. Adjust your head, then select Capture now again.`; return; }
      const batch = new FormData();
      images.forEach(image => batch.append('images',image,'face.jpg'));
      try { await send('/save_image',batch); }
      catch (error) { images.length = 0; showProgress(); throw error; }
      if (run !== generation) return;
      stop(); location.assign('/attendance'); return;
    }
    form.append('session_id',main.dataset.session);
    const result = await send('/mark_attendance',form);
    if (run !== generation) return;
    stop();
    start.disabled = true;
    status.textContent = result.created ? 'Attendance recorded.' : 'Already marked for this session.';
    await Promise.allSettled([records(), refreshSessions()]);
  } catch (error) {
    if (run !== generation) return;
    status.textContent = error.message;
    if ([401,403,409,429].includes(error.code) || attempts >= 8) {
      stop();
      status.textContent += ' Enable the camera to retry when ready.';
    } else if (error.code === 503) delay = 2500;
    else if (error.code === 422) { delay = 2000; }
  } finally {
    busy = false;
    if (stream) {
      if (attempts >= 8) { stop(); status.textContent += ' Capture paused. Enable camera to continue.'; }
      else { const nextRun=generation; trackingTimer=setTimeout(()=>guideCapture(nextRun),delay); }
    }
  }
}
capture.addEventListener('click',tick);
records().catch(() => { const list = document.querySelector('#records'); if (list) list.textContent = 'Unable to load records. Refresh to retry.'; });

// Poll only while visible; keep the current selection and never restart the camera automatically.
let refreshing = false;
async function refreshSessions() {
  if (enroll || !sessionChoice || document.hidden || refreshing) return;
  refreshing = true;
  const feedback = document.querySelector('#session-feedback');
  try {
    const response = await fetch('/attendance/live', {cache:'no-store'});
    if (response.status === 401 || response.status === 403) { stop(); location.assign('/login'); return; }
    if (!response.ok) throw Error('Unable to refresh sessions. Retrying…');
    const {sessions} = await response.json();
    const previous = main.dataset.session;
    const next = sessions.some(s => String(s.id) === previous) ? previous : String(sessions[0]?.id || '');
    if (previous !== next) { stop(); main.dataset.session = next; if (!status.textContent.startsWith('Attendance recorded') && !status.textContent.startsWith('Already marked')) status.textContent = next ? 'Enable camera for the selected session.' : 'Waiting for a session.'; }
    sessionChoice.replaceChildren(...(sessions.length ? sessions.map(s => new Option(`${s.title} · ${s.subject} / ${s.class_name} · ${s.deadline}`, String(s.id))) : [new Option('No available sessions','')]));
    sessionChoice.value = next;
    sessionChoice.disabled = !next;
    start.disabled = !next || !!stream || starting;
    feedback.textContent = sessions.length ? `${sessions.length} available · updates automatically` : 'No eligible unmarked session. Updates automatically.';
  } catch (error) { feedback.textContent = error.message; }
  finally { refreshing = false; }
}
if (!enroll) { refreshSessions(); setInterval(refreshSessions, 10000); document.addEventListener('visibilitychange',refreshSessions); }
