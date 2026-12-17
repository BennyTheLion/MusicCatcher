const button = document.querySelector('#record');
const status = document.querySelector('#status');
const result = document.querySelector('#result');
button.onclick = async () => {
  button.disabled = true; result.hidden = true;
  let stream, timer;
  try {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw Error('Microphone requires localhost or HTTPS and a supported browser.');
    stream = await navigator.mediaDevices.getUserMedia({
        audio: {
            echoCancellation: false,
            noiseSuppression: false,
            autoGainControl: false,
            channelCount: 1
        }
    });
    console.log("Microphone:", stream.getAudioTracks()[0].label);
    console.log("Audio settings:", stream.getAudioTracks()[0].getSettings());
    const recorder = new MediaRecorder(stream, {audioBitsPerSecond: 128000});
    const chunks = [];
    const blob = await new Promise((resolve,reject) => {
      recorder.ondataavailable = e => {if(e.data.size) chunks.push(e.data);};
      recorder.onerror = e => reject(e.error || Error('Recording failed'));
      recorder.onstop = () => resolve(new Blob(chunks,{type:recorder.mimeType}));
      recorder.start();
      const start = performance.now();
      status.textContent = 'Recording: 10 s';
      timer = setInterval(() => {
        const remaining = Math.max(0,10-Math.floor((performance.now()-start)/1000));
        status.textContent = `Recording: ${remaining} s`;
        if (!remaining && recorder.state === 'recording') recorder.stop();
      },100);
    });
    clearInterval(timer); stream.getTracks().forEach(t=>t.stop());
    let preview = document.querySelector("#audioPreview");

    if (!preview) {
        preview = document.createElement("audio");
        preview.id = "audioPreview";
        preview.controls = true;
        preview.style.width = "100%";
        preview.style.marginTop = "20px";
        status.after(preview);
    }

    if (preview.src.startsWith("blob:")) {
        URL.revokeObjectURL(preview.src);
    }

    preview.src = URL.createObjectURL(blob);

    console.log("Recording size:", blob.size);
    console.log("Recording type:", blob.type);

    status.textContent = "Recognizing...";
    const form = new FormData(); form.append('audio',blob,'recording.audio');
    const response = await fetch('/api/recognize',{method:'POST',body:form});
    const data = await response.json();
    if (!response.ok) throw Error(data.detail || 'Request failed');
    status.textContent = data.matched ? 'Recognized!' : 'No match. Try again.';
    if(data.matched){document.querySelector('#title').textContent=data.title;document.querySelector('#artist').textContent=data.artist;document.querySelector('#timing').textContent=`Recognition: ${data.seconds} s`;result.hidden=false;}
  } catch(e){status.textContent=e.message;} finally {clearInterval(timer);stream?.getTracks().forEach(t=>t.stop());button.disabled=false;}
};


