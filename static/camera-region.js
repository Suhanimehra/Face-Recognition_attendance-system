'use strict';

// Convert the visible oval's bounding box into native video coordinates.
// The preview uses object-fit: cover and centered object-position.
function faceGuideRegion(videoWidth, videoHeight, videoRect, guideRect) {
  if (![videoWidth, videoHeight, videoRect.width, videoRect.height, guideRect.width, guideRect.height].every(v => Number.isFinite(v) && v > 0)) {
    throw Error('Camera not ready.');
  }
  const scale = Math.max(videoRect.width / videoWidth, videoRect.height / videoHeight);
  const offsetX = (videoWidth * scale - videoRect.width) / 2;
  const offsetY = (videoHeight * scale - videoRect.height) / 2;
  const x = (guideRect.left - videoRect.left + offsetX) / scale;
  const y = (guideRect.top - videoRect.top + offsetY) / scale;
  const width = guideRect.width / scale;
  const height = guideRect.height / scale;
  if (x < -0.01 || y < -0.01 || x + width > videoWidth + 0.01 || y + height > videoHeight + 0.01) {
    throw Error('Face guide is outside the camera preview. Retry after resizing.');
  }
  return {x: Math.max(0, x), y: Math.max(0, y), width, height};
}

function captureFaceRegion(video, guide) {
  const region = faceGuideRegion(video.videoWidth, video.videoHeight, video.getBoundingClientRect(), guide.getBoundingClientRect());
  const scale = Math.min(1, 640 / Math.max(region.width, region.height));
  const width = Math.round(region.width * scale);
  const height = Math.round(region.height * scale);
  if (Math.min(width, height) < 80) throw Error('Camera resolution is too low.');
  // A neutral margin lets the detector estimate a bounding box near the oval
  // boundary without including any pixels from outside the visible guide.
  const pad = Math.ceil(Math.min(width, height) * 0.08);
  const canvas = document.createElement('canvas');
  canvas.width = width + 2 * pad;
  canvas.height = height + 2 * pad;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#808080';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.save();
  ctx.beginPath();
  ctx.ellipse(pad + width / 2, pad + height / 2, width / 2, height / 2, 0, 0, Math.PI * 2);
  ctx.clip();
  ctx.drawImage(video, region.x, region.y, region.width, region.height, pad, pad, width, height);
  ctx.restore();
  return canvas;
}
