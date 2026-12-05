const ALBANIAN_DAYS = [
    "E Diel", "E Hënë", "E Martë", "E Mërkurë", "E Enjte", "E Premte", "E Shtunë"
];

const ALBANIAN_MONTHS = [
    "Janar", "Shkurt", "Mars", "Prill", "Maj", "Qershor",
    "Korrik", "Gusht", "Shtator", "Tetor", "Nëntor", "Dhjetor"
];

let activeMatch = null;
let matchesCache = [];

function renderDate() {
    const now = new Date();
    const dayName = ALBANIAN_DAYS[now.getDay()];
    const day = now.getDate();
    const month = ALBANIAN_MONTHS[now.getMonth()];
    const year = now.getFullYear();
    document.getElementById("current-date").textContent = `${dayName}, ${day} ${month} ${year}`;
}

function renderStreamLinks(match) {
    const container = document.getElementById("modal-stream-links");
    const links = Array.isArray(match.streamLinks) ? match.streamLinks : [];
    container.innerHTML = "";

    if (links.length === 0) {
        container.innerHTML = `<p class="muted-text">Nuk ka lidhje të shtuara ende për këtë ndeshje.</p>`;
        return;
    }

    links.forEach((item, idx) => {
        const row = document.createElement("div");
        row.className = "stream-link-row";

        const anchor = document.createElement("a");
        anchor.className = "stream-link-btn";
        anchor.href = item.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        anchor.textContent = item.label || "Shiko Transmetimin";

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "remove-link-btn";
        removeBtn.textContent = "Fshi";
        removeBtn.addEventListener("click", () => handleDeleteLink(match.id, idx));

        row.appendChild(anchor);
        row.appendChild(removeBtn);
        container.appendChild(row);
    });
}

function syncMatchLinksInCache(matchId, updatedLinks) {
    matchesCache = matchesCache.map((m) =>
        String(m.id) === String(matchId) ? { ...m, streamLinks: updatedLinks } : m
    );
    if (activeMatch && String(activeMatch.id) === String(matchId)) {
        activeMatch = { ...activeMatch, streamLinks: updatedLinks };
        renderStreamLinks(activeMatch);
    }
}

async function handleAddLink(event) {
    event.preventDefault();
    if (!activeMatch) return;

    const labelEl = document.getElementById("stream-label-input");
    const urlEl = document.getElementById("stream-url-input");
    const statusEl = document.getElementById("stream-link-status");

    statusEl.textContent = "Duke shtuar...";

    try {
        const res = await fetch(`/api/matches/${encodeURIComponent(activeMatch.id)}/links`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                label: labelEl.value.trim(),
                url: urlEl.value.trim()
            })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Error");

        syncMatchLinksInCache(activeMatch.id, data);
        labelEl.value = "";
        urlEl.value = "";
        statusEl.textContent = "Lidhja u shtua.";
    } catch (err) {
        statusEl.textContent = err.message || "Gabim gjatë shtimit të lidhjes.";
    }
}

async function handleDeleteLink(matchId, linkIndex) {
    const statusEl = document.getElementById("stream-link-status");
    statusEl.textContent = "Duke fshirë...";

    try {
        const res = await fetch(
            `/api/matches/${encodeURIComponent(matchId)}/links/${linkIndex}`,
            { method: "DELETE" }
        );
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Error");

        syncMatchLinksInCache(matchId, data);
        statusEl.textContent = "Lidhja u fshi.";
    } catch (err) {
        statusEl.textContent = "Gabim gjatë fshirjes.";
    }
}

function renderDaySection(container, label, dayMatches) {
    const heading = document.createElement("div");
    heading.className = "day-group-label";
    heading.textContent = label;
    container.appendChild(heading);

    if (dayMatches.length === 0) {
        const empty = document.createElement("p");
        empty.className = "muted-text day-empty";
        empty.textContent = label === "Sot"
            ? "Nuk ka ndeshje sot për skuadrat e zgjedhura."
            : "Nuk ka ndeshje nesër për skuadrat e zgjedhura.";
        container.appendChild(empty);
        return;
    }

    dayMatches.forEach((match) => {
        const btn = document.createElement("button");
        btn.className = "match-item";
        btn.type = "button";
        btn.innerHTML = `
            <div>
                <div class="match-teams">${match.homeTeam} – ${match.awayTeam}</div>
                <div class="match-comp">${match.competition} • ${match.status}</div>
            </div>
            <div class="match-time">${match.time}</div>
        `;
        btn.addEventListener("click", () => {
            const current = matchesCache.find((m) => String(m.id) === String(match.id)) || match;
            openModal(current);
        });
        container.appendChild(btn);
    });
}

async function loadMatches() {
    const listEl = document.getElementById("matches-list");
    const countEl = document.getElementById("matches-count");

    try {
        const response = await fetch("/api/matches", { cache: "no-store" });
        const data = await response.json();

        if (!response.ok || !Array.isArray(data)) {
            throw new Error(data.error || "Invalid response");
        }

        matchesCache = data;
        countEl.textContent = data.length === 1 ? "1 ndeshje" : `${data.length} ndeshje`;

        const todayMatches = data.filter((m) => m.dayLabel === "Sot");
        const tomorrowMatches = data.filter((m) => m.dayLabel === "Nesër");

        listEl.innerHTML = "";
        renderDaySection(listEl, "Sot", todayMatches);
        renderDaySection(listEl, "Nesër", tomorrowMatches);
    } catch (error) {
        listEl.innerHTML = `<p class="muted-text">Nuk u arrit të ngarkohen ndeshjet.</p>`;
    }
}

function openModal(match) {
    activeMatch = match;
    document.getElementById("modal-competition").textContent = match.competition;
    document.getElementById("modal-teams").textContent = `${match.homeTeam} vs ${match.awayTeam}`;
    document.getElementById("modal-time").textContent =
        `${match.dayLabel} • Ora: ${match.time} • Kanali: ${match.channel}`;

    const infoList = document.getElementById("modal-info-list");
    infoList.innerHTML = `
        <li><strong>Stadiumi:</strong> ${match.stadium}</li>
        <li><strong>Kanali TV:</strong> ${match.channel}</li>
        <li><strong>Info:</strong> ${match.status}</li>
    `;

    document.getElementById("stream-link-status").textContent = "";
    renderStreamLinks(match);
    document.getElementById("match-modal").classList.remove("hidden");
}

function closeModal() {
    activeMatch = null;
    document.getElementById("match-modal").classList.add("hidden");
}

document.getElementById("close-modal").addEventListener("click", closeModal);
document.getElementById("add-stream-link-form").addEventListener("submit", handleAddLink);
document.getElementById("match-modal").addEventListener("click", (e) => {
    if (e.target.id === "match-modal") closeModal();
});
document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeModal();
});

renderDate();
loadMatches();