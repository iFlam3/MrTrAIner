// Cámara en directo de MrTrAIner: frames JPEG a pose-ml por WebSocket (stop-and-wait), el esqueleto dibujado a
// tiza y el ángulo que cuenta medido sobre su articulación. Protocolo de /ws: pose_ml/app.py.
//
// Streamlit vuelve a llamar a esta función cada vez que cambia `data`, y de todos los cleanups que devuelve solo
// ejecuta el último, al desmontar. Por eso la cámara y el socket se crean una sola vez y viven en parentElement:
// las llamadas siguientes solo cambian la configuración y los callbacks.
//
// Hacia Python (setStateValue): session_id (de pose-ml), exercise (cuando cambia) y live. Con data.evidence, cada
// repetición con errores manda una tira de 4 fotos con el esqueleto (setTriggerValue "evidence").

const MAX_SIDE = 640;        // lado mayor del frame enviado: le basta al modelo y se codifica rápido
const QUALITY = 0.7;         // JPEG enviado a pose-ml
const MIN_VISIBILITY = 0.5;  // el mismo umbral que usa pose-ml para medir un ángulo
const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24], [23, 25], [25, 27],
  [27, 29], [27, 31], [29, 31], [24, 26], [26, 28], [28, 30], [28, 32], [30, 32]];
// Articulación que cuenta en cada ejercicio (pose_ml/exercises.py): la del lado más flexionado; en el press, la
// del más extendido. Landmarks de MediaPipe de cada ángulo: extremo, vértice, extremo.
const JOINTS = { squat: ["knee", Math.min], lunge: ["knee", Math.min], pushup: ["elbow", Math.min],
  curl: ["elbow", Math.min], press: ["elbow", Math.max] };
const TRIPLETS = { knee_l: [23, 25, 27], knee_r: [24, 26, 28], elbow_l: [11, 13, 15], elbow_r: [12, 14, 16] };
const CHALK = "rgb(237 237 237 / 0.85)";
const OUTLINE = "rgb(15 15 16 / 0.55)";  // bajo la tiza: el esqueleto se ve también delante de una pared blanca
const ACCENT = "#338ced";  // el azul de los discos de 20 kg
const EVIDENCE = { every: 200, keep: 6000, frames: 4, width: 240 };  // ms entre fotos, ms guardados, fotos, px

const MARKUP = `
  <div class="stage">
    <video muted playsinline></video>
    <canvas></canvas>
    <div class="idle">
      <p class="lead">Ponte de perfil, con el cuerpo entero a la vista</p>
      <p class="note">La imagen no sale de tu equipo: la analiza pose-ml en local y de cada repetición solo se
        guardan los ángulos</p>
    </div>
    <div class="hud" hidden>
      <p class="name"></p>
      <p class="count"><span class="n">0</span><span class="unit">repeticiones</span></p>
    </div>
    <p class="hint" hidden></p>
    <p class="verdict" aria-live="polite" hidden><span class="dot"></span><span class="text"></span></p>
  </div>
  <div class="bar">
    <button type="button" class="primary">Empezar</button>
    <p class="status" role="status">Cámara apagada</p>
  </div>`;

export default function mount(component) {
  const { parentElement } = component;
  let app = parentElement.__mrtrainer;
  if (!app?.root.isConnected) app = parentElement.__mrtrainer = createApp(parentElement);
  app.update(component);
  return () => {
    app.destroy();
    if (parentElement.__mrtrainer === app) delete parentElement.__mrtrainer;
  };
}

function createApp(parent) {
  const root = document.createElement("div");
  root.className = "cam";
  root.innerHTML = MARKUP;  // marcado fijo de este archivo: ningún dato entra por innerHTML
  parent.append(root);
  const $ = (selector) => root.querySelector(selector);
  const stage = $(".stage"), video = $("video"), overlay = $("canvas"), pen = overlay.getContext("2d");
  const button = $("button");
  const grab = document.createElement("canvas"), grabPen = grab.getContext("2d");
  const reported = { live: false };  // último valor mandado a Python: sin reruns por valores repetidos
  let config = {}, api = {}, ws = null, stream = null, live = false, labels = {}, exercise = null;
  let sessionId = null, answers = 0, since = 0, shots = [], lastShot = 0, sentAt = 0;

  button.addEventListener("click", () => (stream ? stop("Parado") : start()));

  function update(component) {
    config = component.data ?? {};
    api = { setState: component.setStateValue, trigger: component.setTriggerValue };
    if (!config.evidence) shots = [];
  }

  function destroy() {
    stop();
    root.remove();
  }

  function report(key, value) {
    if (reported[key] === value) return;
    reported[key] = value;
    api.setState?.(key, value);
  }

  function say(text) { $(".status").textContent = text; }

  function show(selector, text) {
    const node = $(selector);
    node.hidden = !text;
    if (text) node.textContent = text;
  }

  async function start() {
    stop();
    say("Pidiendo permiso para la cámara…");
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false });
    } catch (e) {
      return stop(e.name === "NotAllowedError" ? "Sin permiso para la cámara: actívalo junto a la barra de direcciones"
        : e.name === "NotFoundError" ? "No hay ninguna cámara conectada" : `No se pudo abrir la cámara: ${e.message}`);
    }
    video.srcObject = stream;
    try {
      await video.play();
    } catch (e) {
      return stop(`No se pudo reproducir la cámara: ${e.message}`);
    }
    stage.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
    exercise = null;
    $(".n").textContent = "0";
    $(".name").textContent = "Haz una repetición";
    $(".idle").hidden = true;
    $(".hud").hidden = false;
    show(".verdict", "");
    running(true);
    connect();
  }

  function stop(reason) {
    live = false;
    if (ws) {
      const old = ws;
      ws = null;
      old.close(1000);
    }
    stream?.getTracks().forEach((track) => track.stop());
    stream = null;
    video.srcObject = null;
    pen.clearRect(0, 0, overlay.width, overlay.height);
    shots = [];
    $(".idle").hidden = false;
    $(".hud").hidden = true;
    show(".hint", "");
    running(false);
    report("live", false);
    if (reason) say(reason);
  }

  function running(on) {
    button.textContent = on ? "Parar" : "Empezar";
    button.className = on ? "secondary" : "primary";
  }

  function connect() {
    say("Conectando con pose-ml…");
    const url = config.ws_url || `ws://${location.hostname}:8001/ws`;
    const socket = ws = new WebSocket(url);
    socket.onopen = () => say("Cargando el modelo de pose…");
    socket.onmessage = (event) => {
      if (socket !== ws) return;  // respuesta tardía de una sesión ya parada
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      if (msg.type === "hello") {
        labels = msg.exercises ?? {};
        sessionId = msg.session_id;
        report("session_id", sessionId);
        report("live", live = true);
        answers = 0;
        since = performance.now();
        say("En directo");
      } else if (msg.type === "frame") {
        frame(msg);
      } else if (msg.type === "error") {
        say(msg.detail);
      }
      next();
    };
    socket.onclose = (event) => {
      if (socket !== ws) return;  // ya se paró a mano
      ws = null;
      stop(event.reason || (live ? "Se cortó la conexión con pose-ml" : `No se pudo conectar con pose-ml en ${url}`));
    };
  }

  function next() {  // stop-and-wait: el siguiente frame sale cuando llega la respuesta y hay imagen nueva
    if (!live) return;
    if ("requestVideoFrameCallback" in video) video.requestVideoFrameCallback(send);
    else requestAnimationFrame(send);
  }

  function send() {
    if (!live || ws?.readyState !== WebSocket.OPEN) return;
    if (!video.videoWidth) return next();
    const scale = Math.min(1, MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
    grab.width = Math.round(video.videoWidth * scale);
    grab.height = Math.round(video.videoHeight * scale);
    grabPen.drawImage(video, 0, 0, grab.width, grab.height);
    grab.toBlob((blob) => {
      if (!blob || ws?.readyState !== WebSocket.OPEN) return next();
      sentAt = performance.now();
      ws.send(blob);
    }, "image/jpeg", QUALITY);
  }

  function frame(msg) {
    if (overlay.width !== video.videoWidth || overlay.height !== video.videoHeight) {
      overlay.width = video.videoWidth;
      overlay.height = video.videoHeight;
    }
    pen.clearRect(0, 0, overlay.width, overlay.height);
    if (msg.landmarks) {
      skeleton(pen, msg.landmarks, overlay.width, overlay.height, true);
      protractor(pen, msg.landmarks, msg.angles, msg.exercise, overlay.width, overlay.height);
      if (config.evidence) keep(msg.landmarks);
    }
    show(".hint", msg.landmarks ? "" : "No se te ve: aléjate hasta que entre el cuerpo entero");
    if (msg.exercise && msg.exercise !== exercise) report("exercise", exercise = msg.exercise);
    if (exercise) {
      $(".name").textContent = labels[exercise] ?? exercise;
      $(".n").textContent = String(msg.reps[exercise] ?? 0);
    }
    if (msg.rep) rep(msg.rep);
    answers += 1;
    const now = performance.now();
    if (now - since >= 1000) {
      say(`En directo · ${Math.round((answers * 1000) / (now - since))} fps`);
      answers = 0;
      since = now;
    }
  }

  function rep(r) {
    const verdict = $(".verdict");
    verdict.classList.toggle("bad", !r.valid);
    verdict.querySelector(".text").textContent =
      `Repetición ${r.n} · ${r.valid ? "técnica correcta" : r.faults.join(" · ")}`;
    verdict.hidden = false;
    if (!r.valid && config.evidence) evidence(r);
  }

  function keep(points) {  // fotos pequeñas de los últimos segundos, para la tira de evidencias
    if (sentAt - lastShot < EVIDENCE.every) return;
    lastShot = sentAt;
    const thumb = document.createElement("canvas");
    thumb.width = EVIDENCE.width;
    thumb.height = Math.round((EVIDENCE.width * grab.height) / grab.width);
    thumb.getContext("2d").drawImage(grab, 0, 0, thumb.width, thumb.height);  // grab aún tiene el frame enviado
    shots.push({ t: sentAt, thumb, points });
    while (shots.length && shots[0].t < sentAt - EVIDENCE.keep) shots.shift();
  }

  function evidence(r) {
    const during = shots.filter((s) => s.t >= sentAt - r.duration_s * 1000 - 150);
    if (!during.length) return;
    const k = Math.min(EVIDENCE.frames, during.length);
    const picks = Array.from({ length: k }, (_, j) => during[Math.round((j * (during.length - 1)) / Math.max(1, k - 1))]);
    const { width: w, height: h } = picks[0].thumb;
    const strip = document.createElement("canvas");
    strip.width = w * k;
    strip.height = h;
    const p = strip.getContext("2d");
    picks.forEach((s, j) => {
      p.drawImage(s.thumb, j * w, 0);
      skeleton(p, s.points, w, h, false, j * w);
    });
    strip.toBlob((blob) => {
      if (!blob) return;
      const reader = new FileReader();
      reader.onload = () => api.trigger?.("evidence", { session_id: sessionId, exercise: r.exercise, n: r.n,
        jpeg: String(reader.result).split(",")[1] });
      reader.readAsDataURL(blob);
    }, "image/jpeg", 0.8);
  }

  return { root, update, destroy };
}

function skeleton(pen, points, w, h, mirror, left = 0) {
  const seen = (i) => points[i][2] >= MIN_VISIBILITY;
  const at = (i) => [left + (mirror ? 1 - points[i][0] : points[i][0]) * w, points[i][1] * h];
  const width = Math.max(2, w / 220);
  const bones = new Path2D(), joints = new Path2D();
  for (const [a, b] of BONES) {
    if (!seen(a) || !seen(b)) continue;
    bones.moveTo(...at(a));
    bones.lineTo(...at(b));
  }
  for (let i = 11; i < 33; i++) {  // 0-10 son la cara: no cuentan para los ejercicios
    if (!seen(i)) continue;
    const [x, y] = at(i);
    joints.moveTo(x + width * 1.3, y);
    joints.arc(x, y, width * 1.3, 0, 2 * Math.PI);
  }
  pen.lineCap = "round";
  pen.lineJoin = "round";
  pen.strokeStyle = OUTLINE;  // primero el contorno oscuro, luego la tiza encima
  pen.lineWidth = width * 2;
  pen.stroke(bones);
  pen.lineWidth = width;
  pen.stroke(joints);
  pen.strokeStyle = pen.fillStyle = CHALK;
  pen.stroke(bones);
  pen.fill(joints);
}

// La firma de MrTrAIner: el transportador sobre la articulación que cuenta, con sus grados en vivo.
function protractor(pen, points, angles, exercise, w, h) {
  const [joint, pick] = JOINTS[exercise] ?? [];
  const sides = joint ? ["l", "r"].filter((s) => `${joint}_${s}` in angles) : [];
  if (!sides.length) return;
  const values = sides.map((s) => angles[`${joint}_${s}`]);
  const key = `${joint}_${sides[values.indexOf(pick(...values))]}`;
  const [a, b, c] = TRIPLETS[key].map((i) => [(1 - points[i][0]) * w, points[i][1] * h]);  // en espejo, como el vídeo
  const unit = Math.max(1, w / 640);
  pen.strokeStyle = ACCENT;
  pen.lineCap = "round";
  pen.lineWidth = 4 * unit;
  pen.beginPath();
  pen.moveTo(...a);
  pen.lineTo(...b);
  pen.lineTo(...c);
  pen.stroke();
  const from = Math.atan2(a[1] - b[1], a[0] - b[0]);
  let sweep = Math.atan2(c[1] - b[1], c[0] - b[0]) - from;
  sweep = Math.atan2(Math.sin(sweep), Math.cos(sweep));  // el ángulo interior, entre −π y π
  const r = 28 * unit;
  pen.beginPath();
  pen.moveTo(...b);
  pen.arc(b[0], b[1], r, from, from + sweep, sweep < 0);
  pen.closePath();
  pen.fillStyle = "rgb(51 140 237 / 0.22)";
  pen.fill();
  pen.lineWidth = 2 * unit;
  pen.stroke();
  const out = from + sweep / 2 + Math.PI;  // los grados, por fuera de la articulación: no tapan las piernas
  const x = b[0] + Math.cos(out) * (r + 20 * unit), y = b[1] + Math.sin(out) * (r + 20 * unit);
  const text = `${Math.round(angles[key])}°`;
  pen.font = `600 ${Math.round(18 * unit)}px "Source Code Pro", monospace`;
  pen.textAlign = "center";
  pen.textBaseline = "middle";
  pen.lineWidth = 4 * unit;
  pen.strokeStyle = "rgb(15 15 16 / 0.75)";
  pen.strokeText(text, x, y);
  pen.fillStyle = "#ededed";
  pen.fillText(text, x, y);
}
