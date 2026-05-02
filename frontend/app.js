/**
 * JobFinder — Frontend Application Logic
 *
 * Handles UI interactions, API calls, and dynamic rendering.
 */

const API = "";  // Same-origin; change to "http://localhost:8000" if served separately

// ── State ──
const state = {
    userId: null,
    resumeId: null,
    userName: "",
    jobs: [],
    matches: [],
    applications: [],
    manualQueue: [],
    applicationsFilter: "all",
};

// ── DOM Helpers ──
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function show(el) { el.classList.remove("hidden"); }
function hide(el) { el.classList.add("hidden"); }

// ── Toast Notifications ──
function toast(message, type = "info") {
    const container = $("#toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4000);
}

// ── Loading Overlay ──
function showLoading(text = "Processing…") {
    $("#loadingText").textContent = text;
    show($("#loadingOverlay"));
}
function hideLoading() { hide($("#loadingOverlay")); }

// ── API Helper ──
async function api(path, options = {}) {
    const url = `${API}${path}`;
    const resp = await fetch(url, {
        headers: { "Content-Type": "application/json", ...options.headers },
        ...options,
    });
    if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }));
        throw new Error(err.detail || "API error");
    }
    return resp.json();
}

// ═══════════════════════════════════════════
//  Navigation
// ═══════════════════════════════════════════
function setupNavigation() {
    $$(".nav-link").forEach((link) => {
        link.addEventListener("click", (e) => {
            e.preventDefault();
            const tab = link.dataset.tab;
            $$(".nav-link").forEach((l) => l.classList.remove("active"));
            link.classList.add("active");
            $$(".page").forEach((p) => hide(p));
            const target = $(`#${tab}`);
            if (target) show(target);

            // Load data on tab switch
            if (tab === "jobs") loadJobs();
            if (tab === "applications") loadApplications();
            if (tab === "profile") loadProfile();
        });
    });
}

// ═══════════════════════════════════════════
//  Onboarding
// ═══════════════════════════════════════════
function setupOnboarding() {
    // Check if user exists in localStorage
    const saved = localStorage.getItem("jobfinder_user");
    if (saved) {
        const user = JSON.parse(saved);
        state.userId = user.id;
        state.userName = user.name;
        hide($("#onboarding"));
        show($("#dashboard"));
        $("#userBadge").textContent = `👤 ${user.name}`;
        loadDashboard();
        return;
    }

    $("#btnGetStarted").addEventListener("click", async () => {
        const name = $("#userName").value.trim();
        const email = $("#userEmail").value.trim();
        if (!name || !email) {
            toast("Please enter your name and email", "error");
            return;
        }
        try {
            showLoading("Creating account…");
            const user = await api("/users/", {
                method: "POST",
                body: JSON.stringify({ name, email }),
            });
            state.userId = user.id;
            state.userName = user.name;
            localStorage.setItem("jobfinder_user", JSON.stringify(user));
            hideLoading();
            hide($("#onboarding"));
            show($("#dashboard"));
            $("#userBadge").textContent = `👤 ${user.name}`;
            toast(`Welcome, ${user.name}!`, "success");
            loadDashboard();
        } catch (err) {
            hideLoading();
            toast(err.message, "error");
        }
    });
}

// ═══════════════════════════════════════════
//  Dashboard
// ═══════════════════════════════════════════
async function loadDashboard() {
    try {
        // Load resume if exists
        const resumes = await api(`/resumes/${state.userId}`);
        if (resumes.length > 0) {
            const primary = resumes.find((r) => r.is_primary) || resumes[0];
            state.resumeId = primary.id;
            showResumeStatus(primary);
            $("#btnMatchJobs").disabled = false;
            $("#btnAutoApply").disabled = false;
        }

        // Load stats
        const jobCount = await api("/jobs/count");
        $("#statJobs").textContent = jobCount.total || 0;

        const apps = await api(`/applications/${state.userId}`);
        $("#statApplied").textContent = apps.length;
        state.applications = apps;

        // Auto-run matching if resume and jobs exist
        if (state.resumeId && jobCount.total > 0) {
            const threshold = ($("#settingThreshold")?.value || 60) / 100;
            const matches = await api(
                `/jobs/match/${state.resumeId}?threshold=${threshold}`
            );
            state.matches = matches;
            $("#statMatches").textContent = matches.length;
            if (matches.length > 0) {
                renderMatches(matches);
            }
        }
    } catch {
        // Silently handle first load
    }
}

function showResumeStatus(resume) {
    const skills = JSON.parse(resume.skills || "[]");
    $("#resumeStatus").innerHTML = `
        <strong>Active Resume:</strong> ${resume.filename}
        <span style="color:var(--success)">✓</span>
    `;
    const details = $("#resumeDetails");
    details.innerHTML = `
        <p style="color:var(--text-secondary);font-size:0.9rem">
            <strong>${skills.length}</strong> skills detected
        </p>
        <div class="skill-tags">
            ${skills.map((s) => `<span class="skill-tag">${s}</span>`).join("")}
        </div>
    `;
    show(details);
    $("#statSkills").textContent = skills.length;
}

// ── Resume Upload ──
function setupUpload() {
    const area = $("#uploadArea");
    const fileInput = $("#resumeFile");

    $("#btnBrowse").addEventListener("click", (e) => {
        e.stopPropagation();
        fileInput.click();
    });
    area.addEventListener("click", () => fileInput.click());

    area.addEventListener("dragover", (e) => {
        e.preventDefault();
        area.classList.add("dragover");
    });
    area.addEventListener("dragleave", () => area.classList.remove("dragover"));
    area.addEventListener("drop", (e) => {
        e.preventDefault();
        area.classList.remove("dragover");
        if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
    });

    fileInput.addEventListener("change", () => {
        if (fileInput.files.length) uploadFile(fileInput.files[0]);
    });
}

async function uploadFile(file) {
    if (!state.userId) {
        toast("Please create an account first", "error");
        return;
    }
    showLoading("Parsing resume…");
    try {
        const form = new FormData();
        form.append("file", file);
        const resp = await fetch(`${API}/resumes/upload/${state.userId}`, {
            method: "POST",
            body: form,
        });
        if (!resp.ok) throw new Error("Upload failed");
        const resume = await resp.json();
        state.resumeId = resume.id;
        showResumeStatus(resume);
        $("#btnMatchJobs").disabled = false;
        $("#btnAutoApply").disabled = false;
        hideLoading();
        toast("Resume uploaded and parsed!", "success");
    } catch (err) {
        hideLoading();
        toast(err.message, "error");
    }
}

// ── Action Buttons ──
function setupActions() {
    $("#btnFetchJobs").addEventListener("click", async () => {
        showLoading("Browsing company career pages & fetching jobs…");
        try {
            const keywords = $("#settingKeywords")?.value || "software developer";
            const result = await api(`/jobs/fetch?keywords=${encodeURIComponent(keywords)}`, {
                method: "POST",
            });
            hideLoading();
            const enrichMsg = result.enriched ? `, ${result.enriched} enriched with full JD` : "";
            toast(`Fetched ${result.fetched} jobs, ${result.new_jobs_saved} new${enrichMsg}`, "success");
            $("#statJobs").textContent = result.fetched;
            loadJobs();
        } catch (err) {
            hideLoading();
            toast(err.message, "error");
        }
    });

    $("#btnMatchJobs").addEventListener("click", async () => {
        if (!state.resumeId) return;
        showLoading("Matching your resume against jobs…");
        try {
            const threshold = ($("#settingThreshold")?.value || 60) / 100;
            const matches = await api(
                `/jobs/match/${state.resumeId}?threshold=${threshold}`
            );
            state.matches = matches;
            renderMatches(matches);
            hideLoading();
            $("#statMatches").textContent = matches.length;
            toast(`Found ${matches.length} matching jobs!`, "success");
        } catch (err) {
            hideLoading();
            toast(err.message, "error");
        }
    });

    $("#btnAutoApply").addEventListener("click", async () => {
        if (!state.resumeId || !state.userId) return;
        showLoading("🤖 Running auto-apply pipeline (match → optimize → apply via browser)…");
        try {
            const threshold = ($("#settingThreshold")?.value || 60) / 100;
            const result = await api(
                `/applications/auto-apply/${state.userId}/${state.resumeId}?threshold=${threshold}`,
                { method: "POST" }
            );
            hideLoading();
            const autoCount = result.auto_applied || 0;
            const manualCount = result.manual_followup_needed || 0;
            toast(
                `${result.total_matches} matches → ${result.applications_created} apps created → ${autoCount} auto-applied, ${manualCount} manual follow-up`,
                autoCount > 0 ? "success" : "info"
            );
            loadApplications();
            loadDashboard();
        } catch (err) {
            hideLoading();
            toast(err.message, "error");
        }
    });

    $("#btnRunWorkflow").addEventListener("click", async () => {
        showLoading("⚡ Running full workflow (fetch → match → optimize → auto-apply → notify)…");
        try {
            await api("/workflow/run", { method: "POST" });
            hideLoading();
            toast("Full workflow completed!", "success");
            loadDashboard();
        } catch (err) {
            hideLoading();
            toast(err.message, "error");
        }
    });

    setupApplicationFilters();
}

// ═══════════════════════════════════════════
//  Render Functions
// ═══════════════════════════════════════════

function renderMatches(matches) {
    const container = $("#matchResults");
    const list = $("#matchList");
    show(container);

    if (!matches.length) {
        list.innerHTML = `<p class="placeholder-text">No matches found. Try lowering the threshold or fetching more jobs.</p>`;
        return;
    }

    list.innerHTML = matches
        .map((m) => {
            const pct = Math.round(m.match_score * 100);
            const cls = pct >= 75 ? "score-high" : pct >= 60 ? "score-mid" : "score-low";
            return `
                <div class="match-card">
                    <div class="match-info">
                        <div class="match-title">${esc(m.job_title)}</div>
                        <div class="match-company">${esc(m.company)}</div>
                        <div class="match-skills">
                            ✓ ${m.matched_skills.slice(0, 5).join(", ")}
                            ${m.missing_skills.length ? ` · Missing: ${m.missing_skills.slice(0, 3).join(", ")}` : ""}
                        </div>
                        <div style="margin-top:0.3rem;color:var(--text-muted);font-size:0.8rem">
                            ${esc(m.recommendation)}
                        </div>
                    </div>
                    <div class="match-score ${cls}">${pct}%</div>
                </div>
            `;
        })
        .join("");
}

async function loadJobs() {
    try {
        const search = $("#jobSearch")?.value || "";
        const source = $("#jobFilter")?.value || "";
        const remote = $("#remoteOnly")?.checked || false;

        let url = `/jobs/?limit=100`;
        if (search) url += `&search=${encodeURIComponent(search)}`;
        if (source) url += `&source=${encodeURIComponent(source)}`;
        if (remote) url += `&is_remote=true`;

        const jobs = await api(url);
        state.jobs = jobs;
        renderJobs(jobs);
    } catch (err) {
        toast(err.message, "error");
    }
}

function renderJobs(jobs) {
    const container = $("#jobList");
    if (!jobs.length) {
        container.innerHTML = `<p class="placeholder-text">No jobs found. Fetch jobs from the Dashboard first.</p>`;
        return;
    }

    container.innerHTML = jobs
        .map((j) => `
            <div class="job-card">
                <div class="job-card-header">
                    <div class="job-title">${esc(j.title)}</div>
                    ${j.is_remote
                        ? '<span class="job-badge badge-remote">Remote</span>'
                        : `<span class="job-badge badge-india">${esc(j.country)}</span>`
                    }
                </div>
                <div class="job-company">${esc(j.company)}</div>
                <div class="job-meta">
                    <span>📍 ${esc(j.location || "N/A")}</span>
                    <span>💼 ${esc(j.job_type || "Full-time")}</span>
                    ${j.salary_range ? `<span>💰 ${esc(j.salary_range)}</span>` : ""}
                    <span>🏷️ ${esc(j.source)}</span>
                </div>
                <div class="job-desc">${esc(truncate(j.description, 200))}</div>
                <div class="job-actions">
                    ${j.job_url ? `<a href="${esc(j.job_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">View Job</a>` : ""}
                </div>
            </div>
        `)
        .join("");
}

async function loadApplications() {
    if (!state.userId) return;
    try {
        const [apps, manualResp] = await Promise.all([
            api(`/applications/${state.userId}`),
            api(`/applications/manual/${state.userId}`),
        ]);
        state.applications = apps;
        state.manualQueue = manualResp?.items || [];
        renderManualQueue(state.manualQueue);
        renderApplications(apps);
    } catch (err) {
        toast(err.message, "error");
    }
}

function renderManualQueue(items) {
    const box = $("#manualQueue");
    if (!box) return;

    if (!items || !items.length) {
        box.style.display = "none";
        box.innerHTML = "";
        return;
    }

    box.style.display = "block";
    box.innerHTML = `
        <h3>🧭 Manual Apply Queue (${items.length})</h3>
        <p style="color:var(--text-muted);margin-bottom:0.8rem">These jobs could not be submitted automatically. Use the updated resume and apply later.</p>
        <div style="display:grid;gap:0.7rem">
            ${items.map((a) => `
                <div class="app-card" style="margin:0">
                    <div style="flex:1">
                        <div style="font-weight:600">${esc(a.job_title)}</div>
                        <div style="color:var(--accent-light);font-size:0.85rem">${esc(a.company)}</div>
                        <div style="color:var(--warning);font-size:0.8rem;margin-top:0.2rem">Reason: ${esc(a.manual_reason || "Auto-apply could not confirm submission")}</div>
                        <div class="app-actions" style="margin-top:0.5rem;display:flex;gap:0.5rem;flex-wrap:wrap">
                            ${a.job_url ? `<a href="${esc(a.job_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">🔗 Open Job</a>` : ""}
                            ${a.has_optimized_resume ? `<button class="btn btn-outline btn-sm" onclick="viewResumePDF(${a.id})">👁 View PDF Resume</button>` : ""}
                            ${a.has_optimized_resume ? `<button class="btn btn-primary btn-sm" onclick="downloadResumePDF(${a.id})">📥 Updated Resume PDF</button>` : ""}
                            ${a.has_optimized_resume ? `<button class="btn btn-accent btn-sm" onclick="viewResume(${a.id})">📄 View Resume</button>` : ""}
                            <button class="btn btn-sm" style="background:var(--success);color:#fff" onclick="markAsApplied(${a.id})">✅ Mark Applied After Manual</button>
                        </div>
                    </div>
                    <span class="app-status status-ready">MANUAL</span>
                </div>
            `).join("")}
        </div>
    `;
}

function renderApplications(apps) {
    const container = $("#appList");
    const filtered = (apps || []).filter((a) => {
        if (state.applicationsFilter === "auto") {
            const isApplied = (a.status || "").toLowerCase() === "applied";
            return isApplied && !a.needs_manual_apply;
        }
        if (state.applicationsFilter === "manual") {
            return !!a.needs_manual_apply;
        }
        return true;
    });

    if (!filtered.length) {
        const label =
            state.applicationsFilter === "auto"
                ? "No auto-applied jobs yet."
                : state.applicationsFilter === "manual"
                    ? "No manual-queue jobs right now."
                    : "No applications yet. Match and apply to jobs from the Dashboard.";
        container.innerHTML = `<p class="placeholder-text">${label}</p>`;
        return;
    }

    container.innerHTML = filtered
        .map((a) => {
            const isReady = a.status === 'ready' || a.status === 'READY';
            const isApplied = a.status === 'applied' || a.status === 'APPLIED';
            const needsManual = !!a.needs_manual_apply;
            const statusLabel = isReady ? 'READY TO APPLY' : a.status.toUpperCase();
            const statusClass = isReady ? 'ready' : a.status.toLowerCase();
            return `
            <div class="app-card">
                <div style="flex:1">
                    <div style="font-weight:600">${esc(a.job_title)}</div>
                    <div style="color:var(--accent-light);font-size:0.85rem">${esc(a.company)}</div>
                    <div style="color:var(--text-muted);font-size:0.8rem">
                        Match: ${Math.round(a.match_score * 100)}%
                        · ${a.is_remote ? '🌐 Remote' : '📍 ' + esc(a.location || a.country || 'N/A')}
                        ${a.applied_at ? ` · Applied: ${new Date(a.applied_at).toLocaleDateString()}` : ''}
                    </div>
                    ${needsManual ? `<div style="color:var(--warning);font-size:0.8rem;margin-top:0.2rem">Manual follow-up: ${esc(a.manual_reason || 'Auto-submit not confirmed')}</div>` : ''}
                    <div class="app-actions" style="margin-top:0.5rem;display:flex;gap:0.5rem;flex-wrap:wrap">
                        ${a.job_url ? `<a href="${esc(a.job_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">🔗 Apply on Career Page</a>` : ''}
                        ${a.has_optimized_resume ? `<button class="btn btn-outline btn-sm" onclick="viewResumePDF(${a.id})">👁 View PDF Resume</button>` : ''}
                        ${a.has_optimized_resume ? `<button class="btn btn-accent btn-sm" onclick="viewResume(${a.id})">📄 View Resume</button>` : ''}
                        ${a.has_optimized_resume ? `<button class="btn btn-primary btn-sm" onclick="downloadResumePDF(${a.id})">📥 Download PDF</button>` : ''}
                        ${isReady ? `<button class="btn btn-sm" style="background:#8b5cf6;color:#fff" onclick="browserApply(${a.id})">🤖 Auto-Apply</button>` : ''}
                        ${isReady ? `<button class="btn btn-sm" style="background:var(--success);color:#fff" onclick="markAsApplied(${a.id})">✅ I Applied</button>` : ''}
                    </div>
                </div>
                <span class="app-status status-${statusClass}">${statusLabel}</span>
            </div>
        `}).join("");
}

function setupApplicationFilters() {
    const allBtn = $("#appsFilterAll");
    const autoBtn = $("#appsFilterAuto");
    const manualBtn = $("#appsFilterManual");
    if (!allBtn || !autoBtn || !manualBtn) return;

    const applyFilter = (mode) => {
        state.applicationsFilter = mode;

        allBtn.classList.toggle("btn-outline", mode !== "all");
        autoBtn.classList.toggle("btn-outline", mode !== "auto");
        manualBtn.classList.toggle("btn-outline", mode !== "manual");

        renderApplications(state.applications || []);
    };

    allBtn.addEventListener("click", () => applyFilter("all"));
    autoBtn.addEventListener("click", () => applyFilter("auto"));
    manualBtn.addEventListener("click", () => applyFilter("manual"));

    applyFilter(state.applicationsFilter || "all");
}

async function viewResume(applicationId) {
    showLoading("Loading optimized resume…");
    try {
        const data = await api(`/applications/resume/${applicationId}`);
        hideLoading();
        // Show in a modal overlay
        const overlay = document.createElement('div');
        overlay.className = 'resume-modal-overlay';
        overlay.innerHTML = `
            <div class="resume-modal">
                <div class="resume-modal-header">
                    <h3>📄 Optimized Resume</h3>
                    <div style="display:flex;gap:0.5rem">
                        <button class="btn btn-primary btn-sm" onclick="downloadResumePDF(${applicationId})">📥 Download PDF</button>
                        <button class="btn btn-outline btn-sm" onclick="this.closest('.resume-modal-overlay').remove()">✕ Close</button>
                    </div>
                </div>
                <pre class="resume-modal-content">${esc(data.resume_text)}</pre>
            </div>
        `;
        document.body.appendChild(overlay);
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) overlay.remove();
        });
    } catch (err) {
        hideLoading();
        toast(err.message, 'error');
    }
}

function downloadResumePDF(applicationId) {
    const url = `${API}/applications/resume/${applicationId}/pdf`;
    const a = document.createElement('a');
    a.href = url;
    a.download = `resume_${applicationId}.pdf`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
}

function viewResumePDF(applicationId) {
    const url = `${API}/applications/resume/${applicationId}/pdf`;
    window.open(url, "_blank", "noopener");
}

async function markAsApplied(applicationId) {
    try {
        await api(`/applications/${applicationId}/status?status=applied`, { method: "PUT" });
        toast("Marked as applied! Good luck! 🎉", "success");
        loadApplications();
    } catch (err) {
        toast(err.message, "error");
    }
}

// ── Settings ──
function setupSettings() {
    const slider = $("#settingThreshold");
    const display = $("#thresholdValue");
    if (slider && display) {
        slider.addEventListener("input", () => {
            display.textContent = `${slider.value}%`;
        });
    }
}

// ── Job search / filter ──
function setupJobFilters() {
    ["jobSearch", "jobFilter", "remoteOnly"].forEach((id) => {
        const el = $(`#${id}`);
        if (el) el.addEventListener("change", loadJobs);
    });
    const search = $("#jobSearch");
    if (search) {
        let timer;
        search.addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(loadJobs, 400);
        });
    }
}

// ── Utils ──
function esc(str) {
    if (!str) return "";
    const el = document.createElement("span");
    el.textContent = str;
    return el.innerHTML;
}

function truncate(text, len) {
    if (!text) return "";
    return text.length > len ? text.slice(0, len) + "…" : text;
}

// ═══════════════════════════════════════════
//  Profile & Job Hunt Tracker
// ═══════════════════════════════════════════
async function loadProfile() {
    if (!state.userId) return;
    try {
        const user = await api(`/users/${state.userId}`);
        $("#profileName").value = user.name || "";
        $("#profileEmail").value = user.email || "";
        $("#profilePhone").value = user.phone || "";
        $("#profileTargetRole").value = user.target_role || "";
        $("#profileTargetLocation").value = user.target_location || "";
        $("#profileWeeklyGoal").value = user.weekly_apply_goal || 20;
        $("#profileLinkedIn").value = user.linkedin_url || "";
        $("#profileNaukri").value = user.naukri_url || "";
        $("#profileHuntStart").value = user.job_hunt_start || "";
        $("#profileHuntDeadline").value = user.job_hunt_deadline || "";

        // Show/hide quick links
        const liLink = $("#linkedinLink");
        if (user.linkedin_url) {
            liLink.href = user.linkedin_url;
            liLink.style.display = "inline-flex";
        } else {
            liLink.style.display = "none";
        }

        // Load tracker
        loadTracker();
    } catch (e) {
        console.error("Failed to load profile", e);
    }
}

async function saveProfile() {
    if (!state.userId) { toast("No user found", "error"); return; }
    const data = {
        name: $("#profileName").value.trim(),
        email: $("#profileEmail").value.trim(),
        phone: $("#profilePhone").value.trim(),
        target_role: $("#profileTargetRole").value.trim(),
        target_location: $("#profileTargetLocation").value.trim(),
        weekly_apply_goal: parseInt($("#profileWeeklyGoal").value) || 20,
        linkedin_url: $("#profileLinkedIn").value.trim() || null,
        naukri_url: $("#profileNaukri").value.trim() || null,
        job_hunt_start: $("#profileHuntStart").value || null,
        job_hunt_deadline: $("#profileHuntDeadline").value || null,
    };
    try {
        await api(`/users/${state.userId}`, { method: "PUT", body: JSON.stringify(data) });
        toast("Profile saved!", "success");
        loadProfile();
    } catch (e) {
        toast("Failed to save profile: " + e.message, "error");
    }
}

async function loadTracker() {
    if (!state.userId) return;
    const el = $("#trackerContent");
    try {
        const t = await api(`/users/${state.userId}/tracker`);
        if (!t.hunt_start || !t.hunt_deadline) {
            el.innerHTML = '<p class="placeholder-text">Set your Job Hunt Start & Deadline dates above, then save to see tracking.</p>';
            return;
        }
        const daysPct = t.total_days > 0 ? Math.min(100, Math.round((t.elapsed_days / t.total_days) * 100)) : 0;
        const weekPct = t.weekly_goal > 0 ? Math.min(100, Math.round((t.this_week_apps / t.weekly_goal) * 100)) : 0;
        const urgency = t.remaining_days <= 14 ? "urgent" : t.remaining_days <= 30 ? "warning" : "normal";

        el.innerHTML = `
            <div class="tracker-grid">
                <div class="tracker-progress">
                    <h4>⏳ Time Progress</h4>
                    <div class="progress-bar-container">
                        <div class="progress-bar ${urgency}" style="width:${daysPct}%"></div>
                    </div>
                    <div class="progress-labels">
                        <span>Day ${t.elapsed_days} of ${t.total_days}</span>
                        <span class="${urgency}-text">${t.remaining_days} days left</span>
                    </div>
                </div>
                <div class="tracker-progress">
                    <h4>📋 This Week's Goal</h4>
                    <div class="progress-bar-container">
                        <div class="progress-bar goal" style="width:${weekPct}%"></div>
                    </div>
                    <div class="progress-labels">
                        <span>${t.this_week_apps} / ${t.weekly_goal} applications</span>
                        <span>${weekPct}%</span>
                    </div>
                </div>
            </div>
            <div class="tracker-stats">
                <div class="stat-card">
                    <div class="stat-number">${t.total_applications}</div>
                    <div class="stat-label">Total Applications</div>
                </div>
                <div class="stat-card applied">
                    <div class="stat-number">${t.applied}</div>
                    <div class="stat-label">Applied</div>
                </div>
                <div class="stat-card ready">
                    <div class="stat-number">${t.ready_to_apply}</div>
                    <div class="stat-label">Ready to Apply</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">${t.total_jobs}</div>
                    <div class="stat-label">Jobs Found</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">${t.india_jobs}</div>
                    <div class="stat-label">India Jobs</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">${t.remote_jobs}</div>
                    <div class="stat-label">Remote Jobs</div>
                </div>
            </div>
        `;
    } catch (e) {
        el.innerHTML = '<p class="placeholder-text">Failed to load tracker data.</p>';
    }
}

async function getProfileSuggestions() {
    if (!state.userId) { toast("No user found", "error"); return; }
    const btn = $("#suggestBtn");
    const resultEl = $("#suggestionsResult");
    btn.disabled = true;
    btn.textContent = "⏳ Generating...";
    hide(resultEl);
    try {
        const s = await api(`/users/${state.userId}/profile-suggestions`, { method: "POST" });
        resultEl.innerHTML = `
            <div class="suggestion-section">
                <h4>Profile Headline</h4>
                <p class="suggestion-text">${esc(s.linkedin_headline || "N/A")}</p>
            </div>
            <div class="suggestion-section">
                <h4>Professional Summary</h4>
                <p class="suggestion-text">${esc(s.linkedin_summary || "N/A")}</p>
            </div>
            <div class="suggestion-section">
                <h4>Skills to Add</h4>
                <div class="skill-tags">${(s.skills_to_add || []).map(sk => `<span class="skill-tag">${esc(sk)}</span>`).join("")}</div>
            </div>
            <div class="suggestion-section">
                <h4>Target Role Keywords</h4>
                <p class="suggestion-text">${esc(s.naukri_title || "N/A")}</p>
            </div>
            <div class="suggestion-section">
                <h4>Keywords to Include</h4>
                <div class="skill-tags">${(s.keywords || []).map(k => `<span class="skill-tag keyword">${esc(k)}</span>`).join("")}</div>
            </div>
            <div class="suggestion-section">
                <h4>💡 Tips</h4>
                <ul class="tips-list">${(s.tips || []).map(t => `<li>${esc(t)}</li>`).join("")}</ul>
            </div>
        `;
        show(resultEl);
        toast("Suggestions generated!", "success");
    } catch (e) {
        toast("Failed to get suggestions: " + e.message, "error");
    } finally {
        btn.disabled = false;
        btn.textContent = "✨ Generate Suggestions";
    }
}

// ═══════════════════════════════════════════
//  Browser Auto-Apply (Company Career Pages)
// ═══════════════════════════════════════════

async function browserApply(applicationId) {
    showLoading("🤖 Auto-applying on career page...");
    try {
        const result = await api(`/browser/apply/${applicationId}`, { method: "POST" });
        hideLoading();
        if (result.success) {
            toast(`Applied to ${result.job_title} at ${result.company}! ${result.message}`, "success");
            loadApplications();
        } else {
            toast(`Auto-apply: ${result.message}`, "error");
        }
    } catch (e) {
        hideLoading();
        toast("Auto-apply failed: " + e.message, "error");
    }
}

async function batchBrowserApply() {
    if (!state.userId) { toast("No user found", "error"); return; }
    showLoading("🤖 Auto-applying to all matched jobs on career pages...");
    try {
        const result = await api(`/browser/apply-batch/${state.userId}`, { method: "POST" });
        hideLoading();
        toast(`Career page auto-apply: ${result.applied} applied, ${result.failed} failed out of ${result.total}`, result.applied > 0 ? "success" : "info");
        loadApplications();
    } catch (e) {
        hideLoading();
        toast("Batch apply failed: " + e.message, "error");
    }
}

async function closeBrowser() {
    try {
        await api("/browser/close", { method: "POST" });
        toast("Browser closed", "info");
    } catch (e) {
        toast("Error closing browser: " + e.message, "error");
    }
}

// ═══════════════════════════════════════════
//  Init
// ═══════════════════════════════════════════
document.addEventListener("DOMContentLoaded", () => {
    setupNavigation();
    setupOnboarding();
    setupUpload();
    setupActions();
    setupSettings();
    setupJobFilters();
});
