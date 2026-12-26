/* Neural voice "Thorsten" (Piper, CC0). Runs in a worker, so that the map stays smooth; the text never leaves the device. */
var SOURCE = 'https://cdn.jsdelivr.net/npm/@mintplex-labs/piper-tts-web@1.0.4/+esm', VOICE = 'de_DE-thorsten-medium';
var piper, queue = Promise.resolve();
/* The library fetches its 18 MB of pronunciation data again for every sentence. Kept in memory, a sentence is ready about two seconds sooner. */
var kept = {}, open = XMLHttpRequest.prototype.open, load = self.fetch;
function keep(url, blob) { kept[url] = kept[url] || URL.createObjectURL(blob); }
XMLHttpRequest.prototype.open = function (method, url) {
  var request = this;
  if (/piper_phonemize\.data$/.test(url) && !kept[url]) this.addEventListener('load', function () { if (request.status === 200 && request.response) keep(url, new Blob([request.response])); });
  return open.call(this, method, kept[url] || url, true);
};
self.fetch = function (url, options) {
  if (!/piper_phonemize\.wasm$/.test(url)) return load(url, options);
  if (kept[url]) return load(kept[url]);
  return load(url, options).then(function (answer) { if (answer.ok) answer.clone().blob().then(function (blob) { keep(url, blob); }); return answer; });
};
onmessage = function (e) {
  var job = e.data;
  queue = queue.then(async function () {
    piper = piper || await import(SOURCE);
    var sound = await piper.predict({ text: job.text, voiceId: VOICE }, function (p) { if (p.total) postMessage({ progress: p.loaded / p.total }); });
    var data = await sound.arrayBuffer();
    postMessage({ id: job.id, audio: data }, [data]);
  }).catch(function (error) { postMessage({ id: job.id, error: String(error) }); });
};
