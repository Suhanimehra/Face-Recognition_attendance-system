'use strict';
// Local guidance only: the server still verifies the submitted oval image.
const TRACKING_ROOT = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21';
let trackerPromise;
function loadFaceTracker() {
  if (!trackerPromise) trackerPromise = (async () => {
    const {FaceLandmarker, FilesetResolver} = await import(`${TRACKING_ROOT}/vision_bundle.mjs`);
    const files = await FilesetResolver.forVisionTasks(`${TRACKING_ROOT}/wasm`);
    const model = await FaceLandmarker.createFromOptions(files, {
      baseOptions: {modelAssetPath:'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task', delegate:'CPU'},
      runningMode:'VIDEO', numFaces:2, minFaceDetectionConfidence:0.5,
      minFacePresenceConfidence:0.5, minTrackingConfidence:0.5
    });
    return {model, edges:FaceLandmarker.FACE_LANDMARKS_TESSELATION};
  })().catch(error => { trackerPromise = null; throw error; });
  return trackerPromise;
}
function assessFace(faces, region, width, height) {
  const inside = p => ((p.x*width-region.x-region.width/2)/(region.width/2))**2 + ((p.y*height-region.y-region.height/2)/(region.height/2))**2 <= 1;
  const relevant = faces.filter(points => points.some(inside));
  if (relevant.length !== 1) return {message:relevant.length ? 'Only one face inside the oval.' : 'Position your face inside the oval.'};
  const points = relevant[0];
  if (points.filter(inside).length / points.length < 0.98) return {message:'Keep your entire face inside the oval.'};
  const xs=points.map(p=>p.x*width), ys=points.map(p=>p.y*height);
  const w=Math.max(...xs)-Math.min(...xs), h=Math.max(...ys)-Math.min(...ys);
  if (w < region.width*0.25 || h < region.height*0.35) return {message:'Move a little closer.'};
  return {points, position:[(Math.min(...xs)+w/2-region.x)/region.width,(Math.min(...ys)+h/2-region.y)/region.height,w/region.width,h/region.height]};
}
function stablePosition(a,b) { return !!a && !!b && a.every((v,i)=>Math.abs(v-b[i]) <= 0.035); }
function drawFaceMesh(canvas, video, points, edges) {
  const rect=video.getBoundingClientRect(), scale=Math.max(rect.width/video.videoWidth,rect.height/video.videoHeight);
  canvas.width=Math.round(rect.width); canvas.height=Math.round(rect.height);
  const ctx=canvas.getContext('2d');
  const map=p=>[p.x*video.videoWidth*scale-(video.videoWidth*scale-rect.width)/2,p.y*video.videoHeight*scale-(video.videoHeight*scale-rect.height)/2];
  const mapped=points.map(map);
  ctx.strokeStyle='rgba(78,255,180,.45)'; ctx.lineWidth=0.7; ctx.beginPath();
  for(const edge of edges || []) { const a=mapped[edge.start], b=mapped[edge.end]; if(a&&b){ctx.moveTo(...a);ctx.lineTo(...b);} }
  ctx.stroke(); ctx.fillStyle='#79ffbf';
  for(const p of mapped){ctx.beginPath();ctx.arc(...p,1.25,0,Math.PI*2);ctx.fill();}
}
