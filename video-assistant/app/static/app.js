// ==================================================
// FRAME — VIDEO ASSISTANT
// Gestion de l'interface et génération du Best Of
// ==================================================


// --------------------------------------------------
// RÉCUPÉRATION DES ÉLÉMENTS HTML
// --------------------------------------------------

const input = document.getElementById("video-input");
const dropZone = document.getElementById("drop-zone");
const fileInfo = document.getElementById("file-info");
const fileName = document.getElementById("file-name");
const fileWarning = document.getElementById("file-warning");
const removeButton = document.getElementById("remove-file");
const generateButton = document.getElementById("generate-button");
const buttonLabel = document.getElementById("button-label");
const cancelButton = document.getElementById("cancel-button");
const notice = document.getElementById("notice");
const result = document.getElementById("result");
const resultVideo = document.getElementById("result-video");
const downloadLink = document.getElementById("download-link");
const analysis = document.getElementById("analysis");
const analysisGrid = document.getElementById("analysis-grid");

const progress = document.getElementById("progress");
const progressFill = document.getElementById("progress-fill");
const progressLabel = document.getElementById("progress-label");
const progressValue = document.getElementById("progress-value");

// Limites (les mêmes que côté serveur)
const MAX_FILE_SIZE = 500 * 1024 * 1024;
const MAX_VIDEO_DURATION = Number(document.body.dataset.maxVideoDuration || 0);

// Au-delà, on prévient que le traitement sera long
const HEAVY_FILE_SIZE = 200 * 1024 * 1024;
const HEAVY_DURATION = 180;
const HEAVY_RESOLUTION = 2500;


// --------------------------------------------------
// AFFICHAGE DES RÉGLAGES
// --------------------------------------------------

const settingInputs = document.querySelectorAll(
    ".settings input[type='range']"
);

function updateSettingValue(control) {
    const output = document.getElementById(`${control.id}-value`);

    if (!output) return;

    const value = Number(control.value);

    if (control.id.includes("weight")) {
        output.textContent = value.toFixed(2);
    } else if (control.id === "max-scene-duration") {
        output.textContent = `${value.toFixed(1)} s`;
    } else if (control.id.includes("bestof-duration")) {
        output.textContent = `${value.toFixed(0)} s`;
    } else {
        output.textContent = value.toFixed(1);
    }
}

function setSetting(id, value) {
    const control = document.getElementById(id);

    if (!control) return;

    control.value = value;
    updateSettingValue(control);
}


// Garder la durée minimale du Best Of inférieure ou égale à la maximale
const minDurationInput = document.getElementById("min-bestof-duration");
const maxDurationInput = document.getElementById("max-bestof-duration");

function keepDurationsConsistent(changedControl) {
    if (!minDurationInput || !maxDurationInput) return;

    const minValue = Number(minDurationInput.value);
    const maxValue = Number(maxDurationInput.value);

    if (minValue <= maxValue) return;

    if (changedControl === minDurationInput) {
        // Le minimum dépasse le maximum : on remonte le maximum
        maxDurationInput.value = minValue;
    } else {
        // Le maximum passe sous le minimum : on descend le minimum
        minDurationInput.value = maxValue;
    }

    updateSettingValue(minDurationInput);
    updateSettingValue(maxDurationInput);
}


// --------------------------------------------------
// PRÉRÉGLAGES (SENSIBLE / ÉQUILIBRÉ / STRICT)
// Mêmes valeurs que dans cli.py
// --------------------------------------------------

const PRESETS = {
    sensible: { "k-audio": 0.4, "k-video-cut": 1.5, "k-video-highlight": 0.5 },
    equilibre: { "k-audio": 0.7, "k-video-cut": 2.0, "k-video-highlight": 0.7 },
    strict: { "k-audio": 1.2, "k-video-cut": 2.5, "k-video-highlight": 1.0 }
};

const presetButtons = document.querySelectorAll(".preset");
const presetCustom = document.getElementById("preset-custom");

function showActivePreset(name) {
    presetButtons.forEach(button => {
        button.setAttribute(
            "aria-checked",
            String(button.dataset.preset === name)
        );
    });

    if (presetCustom) presetCustom.hidden = name !== null;
}

function applyPreset(name) {
    Object.entries(PRESETS[name]).forEach(([id, value]) => {
        setSetting(id, value);
    });

    showActivePreset(name);
}

// Retrouver le préréglage correspondant aux curseurs (ou aucun)
function detectPreset() {
    const match = Object.keys(PRESETS).find(name =>
        Object.entries(PRESETS[name]).every(([id, value]) =>
            Math.abs(Number(document.getElementById(id).value) - value) < 1e-6
        )
    );

    showActivePreset(match || null);
}

presetButtons.forEach(button => {
    button.addEventListener("click", () => {
        if (!isProcessing) applyPreset(button.dataset.preset);
    });
});


// Actualiser les valeurs des réglages
settingInputs.forEach(control => {
    control.addEventListener("input", () => {
        updateSettingValue(control);
        keepDurationsConsistent(control);

        if (control.id.startsWith("k-")) detectPreset();
    });

    updateSettingValue(control);
});


// Valeurs par défaut des réglages
const resetSettingsButton = document.getElementById("reset-settings");

const defaultSettings = {
    "audio-weight": "0.3",
    "video-weight": "0.7",
    "max-scene-duration": "3",
    "min-bestof-duration": "30",
    "max-bestof-duration": "60"
};

if (resetSettingsButton) {
    resetSettingsButton.addEventListener("click", () => {
        Object.entries(defaultSettings).forEach(([id, value]) => {
            setSetting(id, value);
        });

        applyPreset("equilibre");

        const original = document.querySelector(
            "input[name='output_format'][value='original']"
        );
        if (original) original.checked = true;
    });
}


// --------------------------------------------------
// GESTION DES FICHIERS VIDÉO
// --------------------------------------------------

const allowedExtensions = [".mp4", ".mov", ".avi", ".mkv", ".webm"];

let selectedFile = null;
let fileBlocked = false;
let isProcessing = false;

detectPreset();


function formatDuration(seconds) {
    const minutes = Math.floor(seconds / 60);
    const rest = Math.round(seconds % 60);

    if (minutes === 0) return `${rest} s`;

    return `${minutes} min ${String(rest).padStart(2, "0")}`;
}


function showWarning(message, blocking = false) {
    fileWarning.textContent = message;
    fileWarning.classList.toggle("blocking", blocking);
    fileWarning.hidden = false;
}

function hideWarning() {
    fileWarning.hidden = true;
    fileWarning.textContent = "";
}


// Lire durée et résolution de la vidéo dans le navigateur (sans l'envoyer)
function readVideoMetadata(file) {
    return new Promise(resolve => {
        const probe = document.createElement("video");
        const url = URL.createObjectURL(file);
        let settled = false;

        const finish = metadata => {
            if (settled) return;

            settled = true;

            // Arrêter la sonde avant de libérer l'adresse temporaire,
            // sinon le navigateur continue de charger un fichier disparu.
            probe.onerror = null;
            probe.removeAttribute("src");
            probe.load();

            URL.revokeObjectURL(url);
            resolve(metadata);
        };

        probe.preload = "metadata";
        probe.onloadedmetadata = () => finish({
            duration: probe.duration,
            width: probe.videoWidth,
            height: probe.videoHeight
        });
        // Format non lisible par le navigateur (ex. certains MKV/AVI)
        probe.onerror = () => finish(null);
        setTimeout(() => finish(null), 5000);

        probe.src = url;
    });
}


// Prévenir si la vidéo est lourde, bloquer si elle est trop longue
async function checkVideo(file) {
    const metadata = await readVideoMetadata(file);

    // L'utilisateur a pu changer de fichier entre-temps
    if (file !== selectedFile) return;

    const reasons = [];

    if (metadata && Number.isFinite(metadata.duration)) {
        if (MAX_VIDEO_DURATION > 0 && metadata.duration > MAX_VIDEO_DURATION) {
            fileBlocked = true;
            generateButton.disabled = true;

            showWarning(
                `Cette vidéo dure ${formatDuration(metadata.duration)} : ` +
                `la limite est de ${formatDuration(MAX_VIDEO_DURATION)}. ` +
                "Coupe-la ou choisis une vidéo plus courte.",
                true
            );

            notice.textContent = "Vidéo trop longue.";
            return;
        }

        if (metadata.duration > HEAVY_DURATION) {
            reasons.push(`longue (${formatDuration(metadata.duration)})`);
        }

        if (Math.max(metadata.width, metadata.height) >= HEAVY_RESOLUTION) {
            reasons.push(`en ${metadata.width}×${metadata.height}`);
        }
    }

    if (file.size > HEAVY_FILE_SIZE) {
        reasons.push(`lourde (${(file.size / 1024 / 1024).toFixed(0)} Mo)`);
    }

    if (reasons.length > 0) {
        showWarning(
            `Vidéo ${reasons.join(", ")} : l'envoi et le traitement peuvent ` +
            "prendre de longues minutes (parfois plus de 20 min sur le serveur " +
            "gratuit). Laisse la page ouverte pendant la génération."
        );
    }
}


// Sélectionner une vidéo
function setFile(file) {
    if (!file) return;

    const extension = "." + (file.name.split(".").pop() || "").toLowerCase();

    if (!allowedExtensions.includes(extension)) {
        notice.textContent =
            "Format non accepté. Choisis une vidéo MP4, MOV, AVI, MKV ou WEBM.";
        return;
    }

    if (file.size > MAX_FILE_SIZE) {
        notice.textContent = "La vidéo dépasse la limite de 500 Mo.";
        return;
    }

    selectedFile = file;
    fileBlocked = false;

    fileName.textContent =
        `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} Mo`;

    fileInfo.hidden = false;
    generateButton.disabled = false;

    notice.textContent = "Vidéo prête. Tu peux lancer la génération.";

    hideWarning();
    resetResult();

    checkVideo(file);
}


// Supprimer la vidéo sélectionnée
function clearFile() {
    if (isProcessing) return;

    selectedFile = null;
    fileBlocked = false;
    input.value = "";

    fileInfo.hidden = true;
    generateButton.disabled = true;

    notice.textContent = "Sélectionne une vidéo pour commencer.";

    hideWarning();
    resetResult();
}


function resetResult() {
    result.hidden = true;
    analysis.hidden = true;
    document.getElementById("editor").hidden = true;
    analysisGrid.replaceChildren();
    hideProgress();

    resultVideo.pause();
    resultVideo.removeAttribute("src");
    resultVideo.load();

    downloadLink.removeAttribute("href");
}


input.addEventListener("change", () => {
    setFile(input.files[0]);
});

removeButton.addEventListener("click", clearFile);


// --------------------------------------------------
// GLISSER-DÉPOSER
// --------------------------------------------------

["dragenter", "dragover"].forEach(eventName => {
    dropZone.addEventListener(eventName, event => {
        event.preventDefault();
        dropZone.classList.add("dragging");
    });
});

["dragleave", "drop"].forEach(eventName => {
    dropZone.addEventListener(eventName, event => {
        event.preventDefault();
        dropZone.classList.remove("dragging");
    });
});

dropZone.addEventListener("drop", event => {
    if (isProcessing) return;

    const file = event.dataTransfer.files[0];

    if (file) setFile(file);
});


// --------------------------------------------------
// OUTILS POUR LES REQUÊTES HTTP
// --------------------------------------------------

async function readJsonResponse(response) {
    let data;

    try {
        data = await response.json();
    } catch {
        throw new Error(
            `Le serveur a renvoyé une réponse invalide (HTTP ${response.status}).`
        );
    }

    if (!response.ok) {
        throw new Error(
            data.error ||
            data.message ||
            `Erreur du serveur (HTTP ${response.status}).`
        );
    }

    return data;
}


function wait(milliseconds) {
    return new Promise(resolve => setTimeout(resolve, milliseconds));
}


// Erreur spéciale : l'utilisateur a annulé
class CancelledError extends Error {}


// Envoyer la vidéo en suivant le pourcentage transféré
// (fetch ne permet pas de suivre l'envoi, XMLHttpRequest si).
let currentUpload = null;

function uploadWithProgress(url, formData, onProgress) {
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        currentUpload = request;

        request.open("POST", url);
        request.responseType = "json";

        request.upload.addEventListener("progress", event => {
            if (event.lengthComputable) {
                onProgress(event.loaded / event.total * 100);
            }
        });

        request.addEventListener("load", () => {
            currentUpload = null;
            const data = request.response;

            if (!data) {
                reject(new Error(
                    `Le serveur a renvoyé une réponse invalide (HTTP ${request.status}).`
                ));
            } else if (request.status < 200 || request.status >= 300) {
                reject(new Error(
                    data.error ||
                    data.message ||
                    `Erreur du serveur (HTTP ${request.status}).`
                ));
            } else {
                resolve(data);
            }
        });

        request.addEventListener("error", () => {
            currentUpload = null;
            reject(new Error("Impossible d'envoyer la vidéo au serveur."));
        });

        request.addEventListener("abort", () => {
            currentUpload = null;
            reject(new CancelledError("Envoi annulé."));
        });

        request.send(formData);
    });
}


// --------------------------------------------------
// JAUGE DE PROGRESSION ET TEMPS RESTANT
// --------------------------------------------------

// Estimation du temps restant à partir de la vitesse d'avancement
const estimator = {
    phase: null,
    startTime: 0,
    startPercent: 0,

    reset(phase) {
        this.phase = phase;
        this.startTime = 0;
        this.startPercent = 0;
    },

    remaining(percent) {
        const now = Date.now();

        // Le chronomètre démarre au premier avancement mesuré
        if (!this.startTime) {
            this.startTime = now;
            this.startPercent = percent;
            return null;
        }

        const elapsed = (now - this.startTime) / 1000;
        const done = percent - this.startPercent;

        // Attendre assez de mesures pour une estimation crédible
        if (elapsed < 8 || done < 2 || percent >= 100) return null;

        return elapsed / done * (100 - percent);
    }
};

function formatRemaining(seconds) {
    if (seconds < 60) return "moins d'une minute restante";

    return `environ ${Math.round(seconds / 60)} min restantes`;
}

function setProgress(label, percent) {
    const value = Math.max(0, Math.min(100, Math.round(percent || 0)));

    if (estimator.phase !== label) estimator.reset(label);

    const remaining = estimator.remaining(value);

    progress.hidden = false;
    progress.setAttribute("aria-valuenow", String(value));
    progressFill.style.width = `${value}%`;
    progressLabel.textContent = remaining === null
        ? label
        : `${label} · ${formatRemaining(remaining)}`;
    progressValue.textContent = `${value} %`;
}

function hideProgress() {
    progress.hidden = true;
    estimator.reset(null);
}


// --------------------------------------------------
// ANALYSE : GRAPHIQUES ET MINIATURE
// --------------------------------------------------

function showAnalysis(artifacts) {
    analysisGrid.replaceChildren();

    if (!Array.isArray(artifacts) || artifacts.length === 0) {
        analysis.hidden = true;
        return;
    }

    artifacts.forEach(artifact => {
        const figure = document.createElement("figure");
        const image = document.createElement("img");
        const caption = document.createElement("figcaption");

        image.src = artifact.url;
        image.alt = artifact.title;
        image.loading = "lazy";
        caption.textContent = artifact.title;

        figure.append(image, caption);
        analysisGrid.append(figure);
    });

    analysis.hidden = false;
}


// --------------------------------------------------
// ANNULATION
// --------------------------------------------------

let cancelUrl = null;
let cancelRequested = false;

cancelButton.addEventListener("click", async () => {
    if (!isProcessing || cancelRequested) return;

    cancelRequested = true;
    cancelButton.disabled = true;
    cancelButton.textContent = "Annulation...";

    // Pendant l'envoi : interrompre le transfert
    if (currentUpload) {
        currentUpload.abort();
        return;
    }

    // Pendant le traitement : prévenir le serveur, la boucle de suivi
    // s'arrêtera quand il confirmera l'annulation.
    if (cancelUrl) {
        try {
            await fetch(cancelUrl, { method: "POST" });
            notice.textContent = "Annulation en cours...";
        } catch {
            notice.textContent = "Impossible de joindre le serveur pour annuler.";
            cancelRequested = false;
            cancelButton.disabled = false;
            cancelButton.textContent = "Annuler";
        }
    }
});


// --------------------------------------------------
// VERROUILLAGE DE L'INTERFACE PENDANT UN TRAITEMENT
// --------------------------------------------------

const reexportButton = document.getElementById("reexport-button");

function setControlsLocked(locked) {
    isProcessing = locked;

    generateButton.disabled = locked || !selectedFile || fileBlocked;
    input.disabled = locked;
    removeButton.disabled = locked;
    presetButtons.forEach(button => { button.disabled = locked; });

    cancelButton.hidden = !locked;
    cancelButton.disabled = false;
    cancelButton.textContent = "Annuler";

    updateEditorSummary();
}


// --------------------------------------------------
// SUIVI D'UNE TÂCHE SUR LE SERVEUR
// --------------------------------------------------

// Interroge le serveur jusqu'à la fin de la tâche et renvoie son état final.
async function pollJob(statusUrl, progressLabelText) {
    let pollFailures = 0;
    const MAX_POLL_FAILURES = 10;

    while (true) {

        await wait(2500);

        let statusData;

        try {
            const statusResponse = await fetch(statusUrl, {
                method: "GET",
                cache: "no-store"
            });

            // Erreur passagère du proxy de l'hébergeur (502/503/504) :
            // on réessaie au lieu d'abandonner la génération.
            if ([502, 503, 504].includes(statusResponse.status)) {
                throw new Error(`HTTP ${statusResponse.status}`);
            }

            statusData = await readJsonResponse(statusResponse);
            pollFailures = 0;

        } catch (pollError) {
            if (pollError instanceof TypeError || /^HTTP 50[234]$/.test(pollError.message)) {
                pollFailures += 1;

                if (pollFailures <= MAX_POLL_FAILURES) {
                    notice.textContent =
                        "Connexion au serveur perdue, nouvelle tentative...";
                    continue;
                }
            }

            throw pollError;
        }

        if (statusData.status === "queued") {

            buttonLabel.textContent = "EN ATTENTE...";
            setProgress("En attente", 0);

            notice.textContent =
                statusData.message || "Ta vidéo attend le début de l'analyse.";

        } else if (statusData.status === "processing") {

            buttonLabel.textContent = "TRAITEMENT EN COURS...";
            setProgress(progressLabelText, statusData.progress);

            if (!cancelRequested) {
                notice.textContent =
                    statusData.message ||
                    "Analyse du mouvement et du son, puis montage automatique.";
            }

        } else if (statusData.status === "completed") {

            if (!statusData.preview_url || !statusData.download_url) {
                throw new Error(
                    "Le Best Of est terminé, mais les liens du résultat sont manquants."
                );
            }

            setProgress(progressLabelText, 100);
            return statusData;

        } else if (statusData.status === "cancelled") {

            throw new CancelledError(statusData.message || "Génération annulée.");

        } else if (statusData.status === "failed") {

            throw new Error(
                statusData.message ||
                "La génération a échoué. Consulte les logs du serveur."
            );

        } else {

            throw new Error(statusData.message || "État de génération inconnu.");
        }
    }
}


// --------------------------------------------------
// AFFICHAGE DU RÉSULTAT
// --------------------------------------------------

let currentJob = null;

function showResult(statusData, jobId, scroll = true) {
    currentJob = { id: jobId, outputFormat: statusData.output_format || "original" };

    resultVideo.src = statusData.preview_url;
    downloadLink.href = statusData.download_url;

    if (statusData.artifacts) showAnalysis(statusData.artifacts);
    showEditor(statusData.plan);

    result.hidden = false;

    notice.textContent =
        "Ton Best Of est prêt. Tu peux le regarder, le télécharger " +
        "ou ajuster les extraits plus bas.";

    if (scroll) result.scrollIntoView({ behavior: "smooth", block: "start" });
}


// --------------------------------------------------
// ÉDITEUR : CHOIX MANUEL DES EXTRAITS
// --------------------------------------------------

const editor = document.getElementById("editor");
const timeline = document.getElementById("timeline");
const timelineEnd = document.getElementById("timeline-end");
const selectionSummary = document.getElementById("selection-summary");

const clipPanel = document.getElementById("clip-panel");
const sourceVideo = document.getElementById("source-video");
const clipRange = document.getElementById("clip-range");
const clipPlay = document.getElementById("clip-play");
const clipInclude = document.getElementById("clip-include");
const boundButtons = document.querySelectorAll(".clip-bounds button");

// Durée minimale d'un extrait réglé à la main
const MIN_CLIP_SECONDS = 0.5;
// Distance (en pixels) à laquelle on attrape le bord d'un extrait
const EDGE_GRAB_PIXELS = 10;

let editorClips = [];
let editorDuration = 1;
let activeIndex = -1;

function formatSeconds(seconds) {
    return `${seconds.toFixed(1).replace(".", ",")} s`;
}

function clipLabel(clip) {
    return `${formatSeconds(clip.start)} → ${formatSeconds(clip.end)}`;
}

// Met à jour la position, la taille et les libellés d'un bloc
function renderClip(clip) {
    const element = clip.element;

    element.style.left = `${clip.start / editorDuration * 100}%`;
    element.style.width = `${(clip.end - clip.start) / editorDuration * 100}%`;
    element.title = clipLabel(clip);
    element.setAttribute("aria-label", `Extrait ${clipLabel(clip)}`);
    element.setAttribute("aria-pressed", String(clip.selected));
}

function showEditor(plan) {
    timeline.replaceChildren();
    editorClips = [];
    activeIndex = -1;
    clipPanel.hidden = true;

    if (!plan || !Array.isArray(plan.candidates) || plan.candidates.length === 0) {
        editor.hidden = true;
        return;
    }

    editorDuration = plan.video_duration || 1;

    [...plan.candidates]
        .sort((a, b) => a.start - b.start)
        .forEach((candidate, index) => {
            const element = document.createElement("button");
            element.type = "button";
            element.className = "clip";

            const clip = {
                element,
                start: candidate.start,
                end: candidate.end,
                selected: Boolean(candidate.selected),
                score: candidate.score || 0
            };

            element.addEventListener("click", () => {
                if (!isProcessing) setActiveClip(index);
            });

            renderClip(clip);
            editorClips.push(clip);
            timeline.append(element);
        });

    timelineEnd.textContent = formatSeconds(editorDuration);
    editor.hidden = false;
    updateEditorSummary();
}


// --------------------------------------------------
// Extrait actif : aperçu, inclusion, bornes
// --------------------------------------------------

function setActiveClip(index) {
    editorClips.forEach((clip, i) => {
        clip.element.classList.toggle("active", i === index);
    });

    activeIndex = index;

    // Charger la vidéo source au premier usage seulement
    const sourceUrl = `/api/source/${currentJob.id}`;

    if (!sourceVideo.src.endsWith(sourceUrl)) {
        sourceVideo.src = sourceUrl;
    }

    clipPanel.hidden = false;
    updateClipPanel();

    sourceVideo.pause();
    seekSource(editorClips[index].start);
}

function seekSource(time) {
    if (sourceVideo.readyState >= 1) {
        sourceVideo.currentTime = time;
    } else {
        sourceVideo.addEventListener(
            "loadedmetadata",
            () => { sourceVideo.currentTime = time; },
            { once: true }
        );
    }
}

function updateClipPanel() {
    const clip = editorClips[activeIndex];

    if (!clip) return;

    clipRange.textContent =
        `${clipLabel(clip)} · ${formatSeconds(clip.end - clip.start)}`;
    clipInclude.checked = clip.selected;

    boundButtons.forEach(button => {
        button.disabled = isProcessing;
    });
}

// Limites d'une borne : sans chevaucher les voisins, durée minimale respectée
function boundLimits(index, bound) {
    const clip = editorClips[index];
    const previous = editorClips[index - 1];
    const next = editorClips[index + 1];

    if (bound === "start") {
        return [previous ? previous.end : 0, clip.end - MIN_CLIP_SECONDS];
    }

    return [clip.start + MIN_CLIP_SECONDS, next ? next.start : editorDuration];
}

function setBound(index, bound, value) {
    const [low, high] = boundLimits(index, bound);
    const clip = editorClips[index];

    clip[bound] = Math.round(Math.min(Math.max(value, low), high) * 100) / 100;

    renderClip(clip);
    updateClipPanel();
    updateEditorSummary();
}

clipInclude.addEventListener("change", () => {
    const clip = editorClips[activeIndex];

    if (!clip || isProcessing) return;

    clip.selected = clipInclude.checked;
    renderClip(clip);
    updateEditorSummary();
});

boundButtons.forEach(button => {
    button.addEventListener("click", () => {
        if (activeIndex < 0 || isProcessing) return;

        const bound = button.dataset.bound;
        const clip = editorClips[activeIndex];

        setBound(activeIndex, bound, clip[bound] + Number(button.dataset.delta));
        seekSource(clip[bound]);
    });
});

// Revoir l'extrait dans la vidéo source, en s'arrêtant à sa fin
clipPlay.addEventListener("click", () => {
    const clip = editorClips[activeIndex];

    if (!clip) return;

    seekSource(clip.start);
    sourceVideo.play().catch(() => {});
});

sourceVideo.addEventListener("timeupdate", () => {
    const clip = editorClips[activeIndex];

    if (clip && !sourceVideo.paused && sourceVideo.currentTime >= clip.end) {
        sourceVideo.pause();
    }
});


// --------------------------------------------------
// Tirer les bords de l'extrait actif à la souris
// --------------------------------------------------

let dragBound = null;

function timeAt(clientX) {
    const rect = timeline.getBoundingClientRect();
    return (clientX - rect.left) / rect.width * editorDuration;
}

timeline.addEventListener("pointerdown", event => {
    const clip = editorClips[activeIndex];

    if (!clip || isProcessing) return;

    const rect = clip.element.getBoundingClientRect();

    if (Math.abs(event.clientX - rect.left) <= EDGE_GRAB_PIXELS) {
        dragBound = "start";
    } else if (Math.abs(event.clientX - rect.right) <= EDGE_GRAB_PIXELS) {
        dragBound = "end";
    } else {
        return;
    }

    event.preventDefault();
    timeline.setPointerCapture(event.pointerId);
    timeline.classList.add("dragging");
});

timeline.addEventListener("pointermove", event => {
    if (dragBound) setBound(activeIndex, dragBound, timeAt(event.clientX));
});

function endDrag(event) {
    if (!dragBound) return;

    seekSource(editorClips[activeIndex][dragBound]);
    dragBound = null;
    timeline.classList.remove("dragging");

    if (timeline.hasPointerCapture(event.pointerId)) {
        timeline.releasePointerCapture(event.pointerId);
    }
}

timeline.addEventListener("pointerup", endDrag);
timeline.addEventListener("pointercancel", endDrag);


// --------------------------------------------------
// Sélection envoyée au serveur
// --------------------------------------------------

function selectedSegments() {
    return editorClips
        .filter(clip => clip.selected)
        .map(clip => [clip.start, clip.end]);
}

function editorCandidates() {
    return editorClips.map(clip => ({
        start: clip.start,
        end: clip.end,
        selected: clip.selected,
        score: clip.score
    }));
}

function updateEditorSummary() {
    if (!selectionSummary) return;

    const segments = selectedSegments();
    const total = segments.reduce((sum, [start, end]) => sum + end - start, 0);

    selectionSummary.textContent =
        `${segments.length} extrait${segments.length > 1 ? "s" : ""} · ` +
        `${formatSeconds(total)} au total`;

    reexportButton.disabled = isProcessing || segments.length === 0;
}

reexportButton.addEventListener("click", async () => {
    if (!currentJob || isProcessing) return;

    const segments = selectedSegments();

    if (segments.length === 0) return;

    cancelUrl = null;
    cancelRequested = false;
    setControlsLocked(true);

    notice.textContent = "Nouveau montage avec ta sélection...";
    setProgress("Montage", 0);

    try {
        const response = await fetch(`/api/reexport/${currentJob.id}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                segments,
                candidates: editorCandidates(),
                output_format: selectedOutputFormat()
            })
        });

        const data = await readJsonResponse(response);
        cancelUrl = data.cancel_url || null;

        const statusData = await pollJob(data.status_url, "Montage");

        showResult(statusData, currentJob.id, false);
        notice.textContent = "Nouveau montage prêt !";
        saveToHistory(currentJob.id, statusData);

    } catch (error) {
        if (!(error instanceof CancelledError)) {
            console.error("Erreur pendant le nouveau montage :", error);
        }

        notice.textContent = error.message || "Le nouveau montage a échoué.";

    } finally {
        hideProgress();
        setControlsLocked(false);
        buttonLabel.textContent = "GÉNÉRER MON BEST OF";
    }
});


// --------------------------------------------------
// HISTORIQUE (gardé dans le navigateur)
// --------------------------------------------------

const HISTORY_KEY = "frame-history";
const HISTORY_SIZE = 8;

const historySection = document.getElementById("history");
const historyList = document.getElementById("history-list");

function readHistory() {
    try {
        return JSON.parse(localStorage.getItem(HISTORY_KEY)) || [];
    } catch {
        return [];
    }
}

function saveToHistory(jobId, statusData) {
    const entry = {
        id: jobId,
        name: selectedFile ? selectedFile.name : "Best Of",
        date: Date.now(),
        preview: statusData.preview_url,
        download: statusData.download_url
    };

    const history = [entry, ...readHistory().filter(item => item.id !== jobId)]
        .slice(0, HISTORY_SIZE);

    try {
        localStorage.setItem(HISTORY_KEY, JSON.stringify(history));
    } catch {
        // Stockage indisponible (navigation privée...) : pas d'historique
    }

    renderHistory();
}

async function renderHistory() {
    const history = readHistory();

    historyList.replaceChildren();
    historySection.hidden = history.length === 0;

    for (const item of history) {
        const row = document.createElement("li");
        const name = document.createElement("span");
        const date = document.createElement("span");
        const watch = document.createElement("a");
        const download = document.createElement("a");

        row.className = "history-item";
        name.className = "history-name";
        date.className = "history-date";

        name.textContent = item.name;
        date.textContent = new Date(item.date).toLocaleString("fr-FR", {
            day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
        });

        watch.href = item.preview;
        watch.target = "_blank";
        watch.rel = "noopener";
        watch.textContent = "Revoir";

        download.href = item.download;
        download.textContent = "Télécharger";

        row.append(name, date, watch, download);
        historyList.append(row);

        // Vérifier que la vidéo est encore sur le serveur
        fetch(`/api/status/${item.id}`, { cache: "no-store" })
            .then(response => response.ok ? response.json() : null)
            .then(data => {
                if (!data || data.status !== "completed") {
                    row.classList.add("expired");
                    watch.remove();
                    download.replaceWith(Object.assign(
                        document.createElement("span"),
                        { className: "history-date", textContent: "Expiré" }
                    ));
                }
            })
            .catch(() => {});
    }
}

renderHistory();


// --------------------------------------------------
// GÉNÉRATION DU BEST OF EN ARRIÈRE-PLAN
// --------------------------------------------------

function selectedOutputFormat() {
    const checked = document.querySelector("input[name='output_format']:checked");
    return checked ? checked.value : "original";
}

generateButton.addEventListener("click", async () => {

    // Éviter les doubles clics
    if (!selectedFile || isProcessing || fileBlocked) return;

    // Vérifier les durées avant d'envoyer la vidéo (l'envoi peut être long)
    if (
        minDurationInput && maxDurationInput &&
        Number(minDurationInput.value) > Number(maxDurationInput.value)
    ) {
        notice.textContent =
            "La durée minimale doit être inférieure ou égale à la durée maximale.";
        return;
    }

    cancelUrl = null;
    cancelRequested = false;
    setControlsLocked(true);

    buttonLabel.textContent = "ENVOI DE LA VIDÉO...";
    notice.textContent = "Envoi de ta vidéo au serveur...";

    result.hidden = true;
    analysis.hidden = true;
    editor.hidden = true;

    const formData = new FormData();
    formData.append("video", selectedFile);

    document.querySelectorAll(".settings input").forEach(control => {
        // Pour les boutons radio, seul le choix coché est envoyé
        if (control.type === "radio" && !control.checked) return;

        formData.append(control.name, control.value);
    });

    try {

        // ÉTAPE 1 : ENVOYER LA VIDÉO
        setProgress("Envoi de la vidéo", 0);

        const data = await uploadWithProgress(
            "/api/generate",
            formData,
            percent => setProgress("Envoi de la vidéo", percent)
        );

        if (!data.job_id || !data.status_url) {
            throw new Error(
                "Le serveur n'a pas fourni les informations de suivi de la génération."
            );
        }

        cancelUrl = data.cancel_url || null;

        // Annulation cliquée pendant les dernières secondes de l'envoi
        if (cancelRequested && cancelUrl) {
            await fetch(cancelUrl, { method: "POST" }).catch(() => {});
        }

        buttonLabel.textContent = "ANALYSE EN COURS...";
        notice.textContent = "Vidéo reçue. Analyse du mouvement et du son...";
        setProgress("Traitement", 0);

        // ÉTAPE 2 : SUIVRE L'AVANCEMENT
        const statusData = await pollJob(data.status_url, "Traitement");

        showResult(statusData, data.job_id);
        saveToHistory(data.job_id, statusData);

    } catch (error) {

        if (!(error instanceof CancelledError)) {
            console.error("Erreur pendant la génération du Best Of :", error);
        }

        notice.textContent = error.message || "Une erreur est survenue. Réessaie.";

        hideProgress();

    } finally {

        setControlsLocked(false);
        buttonLabel.textContent = "GÉNÉRER MON BEST OF";
    }
});
