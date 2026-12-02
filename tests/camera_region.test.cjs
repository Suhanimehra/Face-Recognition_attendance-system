const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync('static/camera-region.js', 'utf8');
const context = vm.createContext({});
vm.runInContext(code, context);
const region = (w,h,preview,guide) => JSON.parse(JSON.stringify(context.faceGuideRegion(w,h,preview,guide)));

test('wide camera feed maps centered cover crop to oval', () => {
  assert.deepEqual(region(1280,720,{left:0,top:0,width:400,height:300},{left:100,top:30,width:200,height:240}),{x:400,y:72,width:480,height:576});
});
test('portrait camera feed maps vertical cover crop to oval', () => {
  assert.deepEqual(region(600,800,{left:20,top:40,width:300,height:225},{left:95,top:70,width:150,height:165}),{x:150,y:235,width:300,height:330});
});
test('crop uses ellipse clipping before drawing camera pixels', () => {
  const calls=[];
  const ctx = Object.fromEntries(['fillRect','save','beginPath','ellipse','clip','drawImage','restore'].map(name=>[name,(...args)=>calls.push([name,...args])]));
  const canvas={getContext:()=>ctx};
  context.document={createElement:()=>canvas};
  const video={videoWidth:1280,videoHeight:720,getBoundingClientRect:()=>({left:0,top:0,width:400,height:300})};
  const guide={getBoundingClientRect:()=>({left:100,top:30,width:200,height:240})};
  assert.equal(context.captureFaceRegion(video,guide),canvas);
  assert.deepEqual(calls.map(c=>c[0]),['fillRect','save','beginPath','ellipse','clip','drawImage','restore']);
  assert.deepEqual(calls[5].slice(2),[400,72,480,576,39,39,480,576]);
  assert.equal(canvas.width,558);
  assert.equal(canvas.height,654);
});
