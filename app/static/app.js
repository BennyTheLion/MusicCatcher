const button = document.querySelector('#record');
const status = document.querySelector('#status');
const result = document.querySelector('#result');
button.onclick = async () => {
  button.disabled = true; result.hidden = true;
    ++searchSequence;
    document.querySelector("#musicSources").replaceChildren();
    document.querySelector("#musicSearchStatus").textContent =
        "Waiting for recognition";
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
    if(data.matched){document.querySelector('#title').textContent=data.title;document.querySelector('#artist').textContent=data.artist;document.querySelector('#timing').textContent=`Recognition: ${data.seconds} s`;result.hidden=false; await searchRecognizedTrack(data);}
  } catch(e){status.textContent=e.message;} finally {clearInterval(timer);stream?.getTracks().forEach(t=>t.stop());button.disabled=false;}
};



const downloadPanel = document.createElement("section");

downloadPanel.innerHTML = `
    <h3>Download MP3</h3>

    <label for="mp3Quality">Audio Quality</label>

    <select id="mp3Quality">
        <option value="original">Original</option>
        <option value="192">192 kbps</option>
        <option value="256">256 kbps</option>
        <option value="320">320 kbps</option>
    </select>

    <button id="downloadDemo" class="download-button">
        Test MP3 Download
    </button>

    <p id="downloadStatus">
        Test track: SoundHelix - Song 1
    </p>
`;

document.querySelector("main").appendChild(downloadPanel);

document.querySelector("#downloadDemo").onclick = () => {
    const quality = document.querySelector("#mp3Quality").value;

    document.querySelector("#downloadStatus").textContent =
        "Preparing test file...";

    window.location.href =
        "/api/download/demo?quality=" +
        encodeURIComponent(quality);
};




const musicSearchPanel = document.createElement("section");

musicSearchPanel.innerHTML = `
    <h3>Music Search</h3>
    <p id="musicSearchStatus">Waiting for recognition</p>
    <div id="musicSources"></div>

    <button
        id="testJamendo"
        class="download-button"
        type="button">
        Test Jamendo Search
    </button>
`;

document.querySelector("main").appendChild(musicSearchPanel);

document.querySelector("#testJamendo").onclick = async () => {
    await searchRecognizedTrack({
        artist: "TriFace",
        title: "Apologies"
    }, true);
};

let searchSequence = 0;

async function searchRecognizedTrack(track, isTest = false) {

    const requestId = ++searchSequence;
    const panel = document.querySelector("#musicSources");
    const info = document.querySelector("#musicSearchStatus");

    panel.replaceChildren();

    const alternatives = isTest
        ? null
        : renderAlternativeSources(panel, track);

    const prefix = isTest ? "Test: " : "";

    info.textContent =
        prefix + "Searching for " +
        track.artist + " - " + track.title;

    try {
        const params = new URLSearchParams({
            artist: track.artist || "",
            title: track.title || ""
        });

        const response = await fetch(
            "/api/search?" + params.toString(),
            {cache: "no-store"}
        );

        const data = await response.json();

        if (requestId !== searchSequence) {
            return;
        }

        console.log("Search response:", data);

        if (!response.ok) {
            throw new Error(data.detail || "Search failed");
        }

        if (data.status === "provider_not_configured") {
            info.textContent = "Jamendo Client ID not configured.";
            return;
        }

        if (!data.sources || data.sources.length === 0) {
            info.textContent = "No downloadable match for " + track.artist + " - " + track.title;
            return;
        }

        info.textContent =
            prefix + "Found " + data.sources.length + " source(s)";

        for (const source of data.sources) {

            const title = document.createElement("p");

            title.textContent =
                source.artist + " - " + source.title;

            panel.insertBefore(title, alternatives);

            const downloadButton = document.createElement("button");

            downloadButton.type = "button";
            downloadButton.className = "download-button";

            downloadButton.textContent =
                "Download MP3 - " + source.provider;

            downloadButton.onclick = () => {
                window.location.assign(source.url);
            };

            panel.insertBefore(downloadButton, alternatives);
        }

    } catch (error) {

        if (requestId === searchSequence) {
            info.textContent = "Search error: " + error.message;
        }

        console.error("Music search error:", error);
    }
}


const diagnosticsEnabled =
    new URLSearchParams(window.location.search)
        .get("debug") === "1";

if (!diagnosticsEnabled) {
    downloadPanel.style.display = "none";
    document.querySelector("#testJamendo").style.display = "none";
}


function renderAlternativeSources(panel, track) {

    const section = document.createElement("div");
    section.className = "alternative-sources";

    const heading = document.createElement("h3");
    heading.textContent = "Alternative Music Sources";

    section.appendChild(heading);

    const trackName = `${track.artist} - ${track.title}`;
    const query = encodeURIComponent(
        `${track.artist} ${track.title}`
    );

    const providers = [
        {
            name: "Bandcamp",
            description: "Free or purchased music files",
            url: "https://bandcamp.com/search?q=" + query
        },
        {
            name: "Beatport",
            description: "Purchase high-quality music",
            url: "https://www.beatport.com/search?q=" + query
        },
        {
            name: "SoundCloud",
            description: "Listen or find artist-enabled downloads",
            url: "https://soundcloud.com/search/sounds?q=" + query
        },
        {
            name: "Ektoplazm",
            description: "Search free psytrance releases",
            url: "https://www.google.com/search?q=" +
                encodeURIComponent("site:ektoplazm.com " + trackName)
        },
        {
            name: "YouTube",
            description: "Find the matching music video",
            url: "https://www.youtube.com/results?search_query=" + query
        }
    ];

    for (const provider of providers) {

        const link = document.createElement("a");
        link.className = "provider-link";
        link.href = provider.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";

        const name = document.createElement("strong");
        name.textContent = provider.name;

        const description = document.createElement("small");
        description.textContent = provider.description;

        link.append(name, description);
        section.appendChild(link);
    }

    const copyButton = document.createElement("button");

    copyButton.type = "button";
    copyButton.className = "download-button";
    copyButton.textContent = "Copy Artist and Track";

    copyButton.onclick = async () => {
        try {
            await navigator.clipboard.writeText(trackName);
            copyButton.textContent = "Copied!";
        } catch {
            copyButton.textContent = "Unable to copy";
        }
    };

    section.appendChild(copyButton);
    panel.appendChild(section);

    return section;
}
