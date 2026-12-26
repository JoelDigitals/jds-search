/* Neural voice "Thorsten" (Piper, CC0). Runs in a worker, so that the map stays smooth; the text never leaves the device. */
var SOURCE = 'https://cdn.jsdelivr.net/npm/@mintplex-labs/piper-tts-web@1.0.4/+esm', VOICE = 'de_DE-thorsten-medium';
var piper, queue = Promise.resolve();
onmessage = function (e) {
  var job = e.data;
  queue = queue.then(async function () {
    piper = piper || await import(SOURCE);
    var sound = await piper.predict({ text: job.text, voiceId: VOICE }, function (p) { if (p.total) postMessage({ progress: p.loaded / p.total }); });
    var data = await sound.arrayBuffer();
    postMessage({ id: job.id, audio: data }, [data]);
  }).catch(function (error) { postMessage({ id: job.id, error: String(error) }); });
};
