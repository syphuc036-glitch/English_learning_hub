(() => {
  "use strict";

  const state = {
    user: null,
    teacherInviteRequired: false,
    storageMode: "local",
    selectedLevel: "all",
    lessons: [],
    currentLesson: null,
    editingLesson: null,
    activeMediaEl: null,
    media: {
      speed: 1,
      pointA: null,
      pointB: null,
      abEnabled: false,
      loopTimer: null,
      lastSavedPos: 0,
      lastSaveTime: 0,
    },
    lectureVideoSpeed: 1,
    searchDebounce: null,
    previewUrls: [],
  };

  const $ = (id) => document.getElementById(id);

  function showToast(message, type = "") {
    const el = document.createElement("div");
    el.className = `toast ${type}`.trim();
    el.textContent = message;
    $("toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3000);
  }

  function formatTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "00:00";
    const total = Math.floor(sec);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function getInitials(name) {
    const parts = (name || "U").trim().split(/\s+/);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, { credentials: "same-origin", ...options });
    let data = {};
    if ((resp.headers.get("content-type") || "").includes("application/json")) {
      data = await resp.json();
    }
    if (!resp.ok) {
      const err = new Error(data.error || `Lỗi (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function getMediaType(file) {
    if (!file) return "";
    if (file.media_type) return file.media_type;
    const ext = (file.ext || "").toLowerCase();
    if ([".mp4", ".webm", ".mov", ".m4v"].includes(ext)) return "video";
    if ([".mp3", ".wav", ".m4a", ".ogg"].includes(ext)) return "audio";
    if (ext === ".pdf") return "pdf";
    return "doc";
  }

  function fileTagText(file) {
    const mt = getMediaType(file);
    if (mt === "video") return "Video";
    if (mt === "audio") return "Audio";
    if (mt === "pdf") return "PDF";
    return (file.ext || "DOC").replace(".", "").toUpperCase();
  }

  function stopAllMedia() {
    if (state.media.loopTimer) {
      clearInterval(state.media.loopTimer);
      state.media.loopTimer = null;
    }
    ["audio-element", "guide-video", "lecture-video", "guide-extra-video", "guide-extra-audio"].forEach((id) => {
      const el = $(id);
      if (el) el.pause();
    });
  }

  function clearPreviewUrls() {
    state.previewUrls.forEach((url) => URL.revokeObjectURL(url));
    state.previewUrls = [];
    ["lecture-upload-preview", "audio-upload-preview", "audio-video-upload-preview"].forEach((id) => {
      const el = $(id);
      el.pause();
      el.removeAttribute("src");
      el.classList.add("hidden");
    });
  }

  // --- Views & Auth ---

  function showAuthView() {
    stopAllMedia();
    $("auth-view").classList.remove("hidden");
    $("app-view").classList.add("hidden");
  }

  function showAppView() {
    $("auth-view").classList.add("hidden");
    $("app-view").classList.remove("hidden");
    $("user-name-label").textContent = state.user.name;
    $("user-avatar").textContent = getInitials(state.user.name);
    $("open-upload-btn").classList.toggle("hidden", state.user.role !== "teacher");
    showLibraryView();
  }

  function showLibraryView() {
    stopAllMedia();
    state.currentLesson = null;
    $("study-view").classList.add("hidden");
    $("library-view").classList.remove("hidden");
    loadLessons();
  }

  function switchAuthTab(tab) {
    const isLogin = tab === "login";
    $("tab-login").classList.toggle("active", isLogin);
    $("tab-login").setAttribute("aria-selected", String(isLogin));
    $("tab-register").classList.toggle("active", !isLogin);
    $("tab-register").setAttribute("aria-selected", String(!isLogin));
    $("login-form").classList.toggle("hidden", !isLogin);
    $("register-form").classList.toggle("hidden", isLogin);
    $("login-error").classList.add("hidden");
    $("register-error").classList.add("hidden");
  }

  function syncInviteCodeField() {
    const show = state.teacherInviteRequired && $("reg-role").value === "teacher";
    $("invite-code-field").classList.toggle("hidden", !show);
  }

  async function loginWith(email, password) {
    const errEl = $("login-error");
    errEl.classList.add("hidden");
    try {
      const data = await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      state.user = data.user;
      showAppView();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    const errEl = $("register-error");
    errEl.classList.add("hidden");
    const role = $("reg-role").value;
    const body = {
      name: $("reg-name").value.trim(),
      email: $("reg-email").value.trim(),
      password: $("reg-password").value,
      role,
    };
    if (role === "teacher") {
      body.invite_code = $("reg-invite-code").value.trim();
    }
    try {
      const data = await apiFetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      state.user = data.user;
      showAppView();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleLogout() {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch (_) {}
    state.user = null;
    showAuthView();
  }

  // --- Lesson Card Grid Library ---

  async function loadLessons() {
    const params = new URLSearchParams();
    const q = $("search-input").value.trim();
    if (q) params.set("q", q);
    if (state.selectedLevel && state.selectedLevel !== "all") {
      params.set("level", state.selectedLevel);
    }

    try {
      const data = await apiFetch(`/api/lessons?${params.toString()}`);
      state.lessons = data.lessons || [];
      renderLessonsGrid();
    } catch (err) {
      if (err.status === 401) showAuthView();
      else showToast(err.message, "error");
    }
  }

  function renderLessonsGrid() {
    const grid = $("lessons-grid");
    const empty = $("lessons-empty");
    grid.innerHTML = "";

    if (!state.lessons.length) {
      grid.classList.add("hidden");
      empty.classList.remove("hidden");
      return;
    }
    grid.classList.remove("hidden");
    empty.classList.add("hidden");

    state.lessons.forEach((lesson) => {
      const card = document.createElement("article");
      card.className = "lesson-card";
      card.addEventListener("click", () => openLesson(lesson.id));

      // Top row: level + done badge + subtle teacher buttons
      const top = document.createElement("div");
      top.className = "card-top-row";

      const badges = document.createElement("div");
      badges.className = "card-badges";

      const levelEl = document.createElement("span");
      levelEl.className = "level-badge";
      levelEl.textContent = lesson.level;
      badges.appendChild(levelEl);

      if (lesson.completed) {
        const doneEl = document.createElement("span");
        doneEl.className = "done-badge";
        doneEl.textContent = "Đã học ✓";
        badges.appendChild(doneEl);
      }
      top.appendChild(badges);

      if (lesson.can_edit) {
        const admin = document.createElement("div");
        admin.className = "card-admin-actions";

        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "micro-btn";
        editBtn.textContent = "Sửa";
        editBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          openEditLesson(lesson.id);
        });
        admin.appendChild(editBtn);

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "micro-btn danger";
        delBtn.textContent = "Xóa";
        delBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          confirmDeleteLesson(lesson);
        });
        admin.appendChild(delBtn);

        top.appendChild(admin);
      }
      card.appendChild(top);

      // Title & description
      const titleEl = document.createElement("h3");
      titleEl.className = "lesson-card-title";
      titleEl.textContent = lesson.title;
      card.appendChild(titleEl);

      if (lesson.description) {
        const descEl = document.createElement("p");
        descEl.className = "lesson-card-desc";
        descEl.textContent = lesson.description;
        card.appendChild(descEl);
      }

      // Footer: media tags + open cue
      const foot = document.createElement("div");
      foot.className = "lesson-card-foot";

      const tags = document.createElement("div");
      tags.className = "media-tags";
      if (lesson.lecture_file) {
        const t = document.createElement("span");
        t.className = "media-tag";
        t.textContent = fileTagText(lesson.lecture_file);
        tags.appendChild(t);
      }
      if (lesson.audio_file) {
        const t = document.createElement("span");
        t.className = "media-tag";
        t.textContent = fileTagText(lesson.audio_file);
        tags.appendChild(t);
      }
      if (lesson.guide_file || lesson.reading_notes) {
        const t = document.createElement("span");
        t.className = "media-tag";
        t.textContent = "Hướng dẫn đọc";
        tags.appendChild(t);
      }
      foot.appendChild(tags);

      const cue = document.createElement("span");
      cue.className = "open-cue";
      cue.textContent = lesson.completed ? "Ôn lại →" : "Vào học →";
      foot.appendChild(cue);

      card.appendChild(foot);
      grid.appendChild(card);
    });
  }

  // --- YouTube-style Vertical Study Room ---

  async function openLesson(lessonId) {
    stopAllMedia();
    try {
      const data = await apiFetch(`/api/lessons/${lessonId}`);
      state.currentLesson = data.lesson;
      renderStudyRoom(data.lesson);
      $("library-view").classList.add("hidden");
      $("study-view").classList.remove("hidden");
      window.scrollTo({ top: 0 });
    } catch (err) {
      if (err.status === 401) showAuthView();
      else showToast(err.message, "error");
    }
  }

  function renderStudyRoom(lesson) {
    $("study-edit-btn").classList.toggle("hidden", !lesson.can_edit);
    updateCompleteBtn(lesson.progress.completed);

    const isVideoLecture = Boolean(
      lesson.lecture_file && getMediaType(lesson.lecture_file) === "video"
    );

    // Stage 1: Lecture video theater vs document header + doc card
    const videoStage = $("lecture-video-stage");
    const vidEl = $("lecture-video");
    const docHeader = $("doc-study-header");
    const docPanel = $("lecture-doc-panel");
    const pdfWrap = $("lecture-pdf-wrap");
    const pdfFrame = $("lecture-pdf-frame");
    const textWrap = $("lecture-text-wrap");
    const lecToggle = $("lecture-mode-toggle");
    const lecDl = $("lecture-download-link");

    vidEl.pause();
    vidEl.removeAttribute("src");
    pdfFrame.src = "about:blank";
    videoStage.classList.add("hidden");
    docHeader.classList.add("hidden");
    docPanel.classList.add("hidden");
    pdfWrap.classList.add("hidden");
    textWrap.classList.add("hidden");
    lecToggle.classList.add("hidden");
    lecDl.classList.add("hidden");

    if (isVideoLecture) {
      const vf = lesson.lecture_file;
      vidEl.src = vf.view_url;
      vidEl.playbackRate = state.lectureVideoSpeed;
      $("video-study-title").textContent = lesson.title;
      $("video-study-level").textContent = lesson.level;
      $("video-study-desc").textContent = lesson.description || "";
      $("video-study-desc").classList.toggle("hidden", !lesson.description);
      $("lecture-video-download").href = vf.download_url;
      videoStage.classList.remove("hidden");
    } else {
      $("study-title").textContent = lesson.title;
      $("study-level").textContent = lesson.level;
      $("study-desc").textContent = lesson.description || "";
      $("study-desc").classList.toggle("hidden", !lesson.description);
      docHeader.classList.remove("hidden");

      if (lesson.lecture_file) {
        const lf = lesson.lecture_file;
        const mt = getMediaType(lf);
        docPanel.classList.remove("hidden");
        lecDl.href = lf.download_url;
        lecDl.classList.remove("hidden");
        textWrap.innerHTML = lf.extracted_html || '<p class="doc-empty">Không có nội dung văn bản.</p>';

        if (mt === "pdf") {
          pdfFrame.src = lf.view_url;
          pdfWrap.classList.remove("hidden");
          lecToggle.classList.remove("hidden");
          $("lecture-mode-pdf").classList.add("active");
          $("lecture-mode-text").classList.remove("active");
        } else {
          textWrap.classList.remove("hidden");
        }
      }
    }

    // Stage 2: Reading Guide Media Trainer
    renderMediaTrainer(lesson.audio_file, lesson.progress.last_position_sec || 0);

    // Stage 3: Extra Reading Guide & Notes
    renderGuideExtra(lesson.guide_file, lesson.reading_notes);
  }

  function renderMediaTrainer(file, resumeSec) {
    const card = $("media-card");
    const audioEl = $("audio-element");
    const videoEl = $("guide-video");
    const videoFrame = $("guide-video-frame");

    audioEl.pause();
    videoEl.pause();
    audioEl.removeAttribute("src");
    videoEl.removeAttribute("src");
    videoFrame.classList.add("hidden");

    state.media.pointA = null;
    state.media.pointB = null;
    state.media.abEnabled = false;
    state.media.lastSavedPos = resumeSec || 0;
    state.activeMediaEl = null;

    if (!file) {
      card.classList.add("hidden");
      return;
    }

    card.classList.remove("hidden");
    $("media-download-link").href = file.download_url;

    const isVideo = getMediaType(file) === "video";
    const el = isVideo ? videoEl : audioEl;
    state.activeMediaEl = el;
    if (isVideo) {
      videoFrame.classList.remove("hidden");
    }

    el.src = file.view_url;
    el.playbackRate = state.media.speed;
    if ("preservesPitch" in el) el.preservesPitch = true;

    const onMeta = () => {
      $("time-duration").textContent = formatTime(el.duration);
      if (resumeSec > 0.5 && resumeSec < el.duration - 1) {
        el.currentTime = resumeSec;
      }
      updateMediaUi();
      el.removeEventListener("loadedmetadata", onMeta);
    };
    el.addEventListener("loadedmetadata", onMeta);
    el.load();

    $("play-pause-btn").textContent = "Phát";
    $("time-current").textContent = "00:00";
    $("time-duration").textContent = "00:00";
    updateAbUi();
  }

  function renderGuideExtra(file, notes) {
    const card = $("guide-extra-card");
    const notesEl = $("reading-notes-text");
    const vidWrap = $("guide-extra-video-wrap");
    const vidEl = $("guide-extra-video");
    const audEl = $("guide-extra-audio");
    const pdfWrap = $("guide-pdf-wrap");
    const pdfFrame = $("guide-pdf-frame");
    const textWrap = $("guide-text-wrap");
    const toggle = $("guide-mode-toggle");
    const dl = $("guide-download-link");

    vidEl.pause();
    vidEl.removeAttribute("src");
    audEl.pause();
    audEl.removeAttribute("src");
    pdfFrame.src = "about:blank";

    notesEl.classList.add("hidden");
    vidWrap.classList.add("hidden");
    audEl.classList.add("hidden");
    pdfWrap.classList.add("hidden");
    textWrap.classList.add("hidden");
    toggle.classList.add("hidden");
    dl.classList.add("hidden");

    if (!file && !notes) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");

    if (notes) {
      notesEl.textContent = notes;
      notesEl.classList.remove("hidden");
    }

    if (file) {
      dl.href = file.download_url;
      dl.classList.remove("hidden");
      const mt = getMediaType(file);
      if (mt === "video") {
        vidEl.src = file.view_url;
        vidWrap.classList.remove("hidden");
      } else if (mt === "audio") {
        audEl.src = file.view_url;
        audEl.classList.remove("hidden");
      } else if (mt === "pdf") {
        textWrap.innerHTML = file.extracted_html || '<p class="doc-empty">Không có văn bản.</p>';
        pdfFrame.src = file.view_url;
        pdfWrap.classList.remove("hidden");
        toggle.classList.remove("hidden");
        $("guide-mode-pdf").classList.add("active");
        $("guide-mode-text").classList.remove("active");
      } else {
        textWrap.innerHTML = file.extracted_html || '<p class="doc-empty">Không có văn bản.</p>';
        textWrap.classList.remove("hidden");
      }
    }
  }

  function updateCompleteBtn(done) {
    const btn = $("toggle-complete-btn");
    btn.classList.toggle("active", done);
    btn.textContent = done ? "Đã học ✓" : "Đánh dấu đã học";
  }

  async function saveProgress(patch) {
    if (!state.currentLesson) return null;
    try {
      const data = await apiFetch(`/api/lessons/${state.currentLesson.id}/progress`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      state.currentLesson.progress = data.progress;
      return data.progress;
    } catch (_) {
      return null;
    }
  }

  // --- Shared Audio/Video Trainer Controls ---

  function updateMediaUi() {
    const el = state.activeMediaEl;
    if (!el) return;
    const dur = el.duration || 0;
    const cur = el.currentTime || 0;
    const pct = dur > 0 ? Math.min(100, Math.max(0, (cur / dur) * 100)) : 0;
    $("time-current").textContent = formatTime(cur);
    $("time-duration").textContent = formatTime(dur);
    $("progress-fill").style.width = `${pct}%`;
    $("progress-thumb").style.left = `${pct}%`;
    $("play-pause-btn").textContent = el.paused ? "Phát" : "Dừng";
  }

  function updateAbUi() {
    const el = state.activeMediaEl;
    const dur = el?.duration || 0;
    const { pointA, pointB, abEnabled } = state.media;

    $("set-a-btn").textContent = pointA !== null ? `A: ${formatTime(pointA)}` : "Đặt A";
    $("set-a-btn").classList.toggle("ab-active", pointA !== null);

    $("set-b-btn").textContent = pointB !== null ? `B: ${formatTime(pointB)}` : "Đặt B";
    $("set-b-btn").classList.toggle("ab-active", pointB !== null);

    $("toggle-ab-btn").classList.toggle("ab-active", abEnabled);

    const region = $("ab-region");
    const status = $("loop-status");
    if (dur > 0 && pointA !== null && pointB !== null && pointB > pointA + 0.3) {
      region.style.left = `${(pointA / dur) * 100}%`;
      region.style.width = `${((pointB - pointA) / dur) * 100}%`;
      region.classList.remove("hidden");
    } else {
      region.classList.add("hidden");
    }

    if (abEnabled && pointA !== null && pointB !== null && pointB > pointA + 0.3) {
      status.textContent = `Lặp ${formatTime(pointA)} → ${formatTime(pointB)}`;
      status.classList.remove("hidden");
    } else {
      status.classList.add("hidden");
    }
  }

  function enforceAbLoop() {
    const el = state.activeMediaEl;
    const { pointA, pointB, abEnabled } = state.media;
    if (!el || !abEnabled || pointA === null || pointB === null) return;
    if (pointB <= pointA + 0.3) return;
    if (!el.paused && el.currentTime >= pointB) {
      el.currentTime = pointA;
    }
  }

  function syncLoopTimer() {
    const el = state.activeMediaEl;
    if (el && !el.paused && state.media.abEnabled) {
      if (!state.media.loopTimer) {
        state.media.loopTimer = setInterval(enforceAbLoop, 50);
      }
    } else if (state.media.loopTimer) {
      clearInterval(state.media.loopTimer);
      state.media.loopTimer = null;
    }
  }

  function persistPosition(force = false) {
    const el = state.activeMediaEl;
    if (!el || !state.currentLesson?.audio_file) return;
    const pos = el.currentTime || 0;
    const now = Date.now();
    if (!force && now - state.media.lastSaveTime < 6000) return;
    if (!force && Math.abs(pos - state.media.lastSavedPos) < 1.5) return;
    state.media.lastSavedPos = pos;
    state.media.lastSaveTime = now;
    saveProgress({ last_position_sec: Math.round(pos * 10) / 10 });
  }

  function bindMediaElementEvents(el) {
    el.addEventListener("timeupdate", () => {
      if (state.activeMediaEl !== el) return;
      enforceAbLoop();
      updateMediaUi();
      persistPosition(false);
    });
    el.addEventListener("play", () => {
      if (state.activeMediaEl !== el) return;
      el.playbackRate = state.media.speed;
      updateMediaUi();
      syncLoopTimer();
    });
    el.addEventListener("pause", () => {
      if (state.activeMediaEl !== el) return;
      updateMediaUi();
      syncLoopTimer();
      persistPosition(true);
    });
    el.addEventListener("ended", () => {
      if (state.activeMediaEl !== el) return;
      if (state.media.abEnabled && state.media.pointA !== null && state.media.pointB !== null) {
        el.currentTime = state.media.pointA;
        el.play().catch(() => {});
      } else {
        updateMediaUi();
        syncLoopTimer();
      }
    });
  }

  function seekFromPointer(clientX) {
    const el = state.activeMediaEl;
    if (!el || !el.duration) return;
    const rect = $("progress-track").getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    el.currentTime = ratio * el.duration;
    updateMediaUi();
  }

  // --- Upload / Edit Modal ---

  function openUploadModal(lesson = null) {
    state.editingLesson = lesson;
    clearPreviewUrls();
    $("lesson-form").reset();
    $("lesson-form-error").classList.add("hidden");
    $("modal-title").textContent = lesson ? "Chỉnh sửa bài học" : "Thêm bài học";
    $("lesson-submit-btn").textContent = lesson ? "Lưu thay đổi" : "Lưu bài học";

    $("lesson-title-input").value = lesson ? lesson.title : "";
    $("lesson-level-input").value = lesson ? lesson.level : "Lớp 1";
    $("lesson-topic-input").value = lesson ? lesson.topic : "Giao tiếp";
    $("lesson-desc-input").value = lesson ? lesson.description : "";
    $("lesson-notes-input").value = lesson ? lesson.reading_notes : "";

    const hasOptional = Boolean(
      lesson && (lesson.description || lesson.guide_file || lesson.reading_notes)
    );
    $("optional-details").open = hasOptional;

    const setupSlot = (file, infoId, wrapId, chkId) => {
      $(chkId).checked = false;
      if (lesson && file) {
        $(infoId).textContent = `Hiện tại: ${file.original_name}`;
        $(infoId).classList.remove("hidden");
        $(wrapId).classList.remove("hidden");
      } else {
        $(infoId).textContent = "";
        $(infoId).classList.add("hidden");
        $(wrapId).classList.add("hidden");
      }
    };
    setupSlot(lesson?.lecture_file, "lecture-existing-info", "remove-lecture-wrap", "remove-lecture-chk");
    setupSlot(lesson?.audio_file, "audio-existing-info", "remove-audio-wrap", "remove-audio-chk");
    setupSlot(lesson?.guide_file, "guide-existing-info", "remove-guide-wrap", "remove-guide-chk");

    $("lesson-modal").classList.remove("hidden");
  }

  async function openEditLesson(lessonId) {
    try {
      const data = await apiFetch(`/api/lessons/${lessonId}`);
      openUploadModal(data.lesson);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function closeUploadModal() {
    clearPreviewUrls();
    $("lesson-modal").classList.add("hidden");
    state.editingLesson = null;
  }

  async function handleLessonSubmit(e) {
    e.preventDefault();
    const errEl = $("lesson-form-error");
    errEl.classList.add("hidden");
    const submitBtn = $("lesson-submit-btn");
    const isEdit = Boolean(state.editingLesson);

    const formData = new FormData();
    formData.append("title", $("lesson-title-input").value.trim());
    formData.append("level", $("lesson-level-input").value);
    formData.append("topic", $("lesson-topic-input").value.trim() || "Giao tiếp");
    formData.append("description", $("lesson-desc-input").value.trim());
    formData.append("reading_notes", $("lesson-notes-input").value.trim());

    const lec = $("lecture-file-input").files[0];
    const aud = $("audio-file-input").files[0];
    const gui = $("guide-file-input").files[0];
    if (lec) formData.append("lecture_file", lec);
    if (aud) formData.append("audio_file", aud);
    if (gui) formData.append("guide_file", gui);

    if (isEdit) {
      if ($("remove-lecture-chk").checked) formData.append("remove_lecture", "1");
      if ($("remove-audio-chk").checked) formData.append("remove_audio", "1");
      if ($("remove-guide-chk").checked) formData.append("remove_guide", "1");
    }

    submitBtn.disabled = true;
    const orig = submitBtn.textContent;
    submitBtn.textContent = "Đang tải lên...";

    try {
      const url = isEdit ? `/api/lessons/${state.editingLesson.id}` : "/api/lessons";
      const data = await apiFetch(url, { method: isEdit ? "PUT" : "POST", body: formData });
      showToast(data.message || "Đã lưu.", "success");
      const editedId = state.editingLesson?.id;
      closeUploadModal();
      if (!$("study-view").classList.contains("hidden") && editedId && state.currentLesson?.id === editedId) {
        await openLesson(editedId);
      } else {
        await loadLessons();
      }
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = orig;
    }
  }

  async function confirmDeleteLesson(lesson) {
    if (!window.confirm(`Xóa bài học "${lesson.title}"?`)) return;
    try {
      await apiFetch(`/api/lessons/${lesson.id}`, { method: "DELETE" });
      showToast("Đã xóa bài học.", "success");
      loadLessons();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function isVideoFileObj(file) {
    if (!file) return false;
    if (file.type && file.type.startsWith("video/")) return true;
    return /\.(mp4|webm|mov|m4v)$/i.test(file.name || "");
  }

  function isAudioFileObj(file) {
    if (!file) return false;
    if (file.type && file.type.startsWith("audio/")) return true;
    return /\.(mp3|wav|m4a|ogg)$/i.test(file.name || "");
  }

  // --- Events ---

  function bindEvents() {
    $("tab-login").addEventListener("click", () => switchAuthTab("login"));
    $("tab-register").addEventListener("click", () => switchAuthTab("register"));
    $("login-form").addEventListener("submit", (e) => {
      e.preventDefault();
      loginWith($("login-email").value.trim(), $("login-password").value);
    });
    $("register-form").addEventListener("submit", handleRegister);
    $("reg-role").addEventListener("change", syncInviteCodeField);
    $("demo-teacher-btn").addEventListener("click", () => loginWith("teacher@linguaread.vn", "teacher123"));
    $("demo-student-btn").addEventListener("click", () => loginWith("student@linguaread.vn", "student123"));

    $("brand-home-btn").addEventListener("click", showLibraryView);
    $("logout-btn").addEventListener("click", handleLogout);
    $("open-upload-btn").addEventListener("click", () => openUploadModal(null));

    $("search-input").addEventListener("input", () => {
      clearTimeout(state.searchDebounce);
      state.searchDebounce = setTimeout(loadLessons, 250);
    });

    // Level segmented pills
    document.querySelectorAll("#level-pills .seg-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedLevel = btn.dataset.level;
        document.querySelectorAll("#level-pills .seg-item").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        loadLessons();
      });
    });

    $("back-to-library-btn").addEventListener("click", showLibraryView);
    $("study-edit-btn").addEventListener("click", () => {
      if (state.currentLesson) openUploadModal(state.currentLesson);
    });
    $("toggle-complete-btn").addEventListener("click", async () => {
      if (!state.currentLesson) return;
      const prog = await saveProgress({ completed: !state.currentLesson.progress.completed });
      if (prog) updateCompleteBtn(prog.completed);
    });

    // PDF/Text toggles
    $("lecture-mode-pdf").addEventListener("click", () => {
      $("lecture-mode-pdf").classList.add("active");
      $("lecture-mode-text").classList.remove("active");
      $("lecture-pdf-wrap").classList.remove("hidden");
      $("lecture-text-wrap").classList.add("hidden");
    });
    $("lecture-mode-text").addEventListener("click", () => {
      $("lecture-mode-text").classList.add("active");
      $("lecture-mode-pdf").classList.remove("active");
      $("lecture-pdf-wrap").classList.add("hidden");
      $("lecture-text-wrap").classList.remove("hidden");
    });
    $("guide-mode-pdf").addEventListener("click", () => {
      $("guide-mode-pdf").classList.add("active");
      $("guide-mode-text").classList.remove("active");
      $("guide-pdf-wrap").classList.remove("hidden");
      $("guide-text-wrap").classList.add("hidden");
    });
    $("guide-mode-text").addEventListener("click", () => {
      $("guide-mode-text").classList.add("active");
      $("guide-mode-pdf").classList.remove("active");
      $("guide-pdf-wrap").classList.add("hidden");
      $("guide-text-wrap").classList.remove("hidden");
    });

    // Lecture video speed buttons
    document.querySelectorAll("[data-lec-speed]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const speed = Number(btn.dataset.lecSpeed);
        state.lectureVideoSpeed = speed;
        $("lecture-video").playbackRate = speed;
        document.querySelectorAll("[data-lec-speed]").forEach((b) => {
          b.classList.toggle("active", Number(b.dataset.lecSpeed) === speed);
        });
      });
    });

    // Bind shared trainer events to BOTH audio and guide video
    bindMediaElementEvents($("audio-element"));
    bindMediaElementEvents($("guide-video"));

    $("play-pause-btn").addEventListener("click", () => {
      const el = state.activeMediaEl;
      if (!el || !el.getAttribute("src")) return;
      if (el.paused) el.play().catch(() => showToast("Không thể phát file này.", "error"));
      else el.pause();
    });
    $("rewind-btn").addEventListener("click", () => {
      const el = state.activeMediaEl;
      if (!el) return;
      el.currentTime = Math.max(0, el.currentTime - 5);
      updateMediaUi();
    });
    $("forward-btn").addEventListener("click", () => {
      const el = state.activeMediaEl;
      if (!el || !el.duration) return;
      el.currentTime = Math.min(el.duration, el.currentTime + 5);
      updateMediaUi();
    });

    document.querySelectorAll("#speed-pills .pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const speed = Number(btn.dataset.speed);
        state.media.speed = speed;
        if (state.activeMediaEl) {
          state.activeMediaEl.playbackRate = speed;
          if ("preservesPitch" in state.activeMediaEl) state.activeMediaEl.preservesPitch = true;
        }
        document.querySelectorAll("#speed-pills .pill").forEach((b) => {
          b.classList.toggle("active", Number(b.dataset.speed) === speed);
        });
      });
    });

    $("set-a-btn").addEventListener("click", () => {
      const el = state.activeMediaEl;
      if (!el || !el.duration) return;
      state.media.pointA = el.currentTime;
      if (state.media.pointB !== null && state.media.pointB <= state.media.pointA + 0.3) {
        state.media.pointB = null;
        state.media.abEnabled = false;
      }
      updateAbUi();
    });
    $("set-b-btn").addEventListener("click", () => {
      const el = state.activeMediaEl;
      if (!el || !el.duration) return;
      if (state.media.pointA === null) state.media.pointA = 0;
      if (el.currentTime <= state.media.pointA + 0.3) {
        showToast("Điểm B phải sau điểm A.", "error");
        return;
      }
      state.media.pointB = el.currentTime;
      state.media.abEnabled = true;
      el.currentTime = state.media.pointA;
      updateAbUi();
      syncLoopTimer();
    });
    $("toggle-ab-btn").addEventListener("click", () => {
      const { pointA, pointB } = state.media;
      if (pointA === null || pointB === null || pointB <= pointA + 0.3) {
        showToast("Hãy đặt điểm A và B trước.", "error");
        return;
      }
      state.media.abEnabled = !state.media.abEnabled;
      updateAbUi();
      syncLoopTimer();
    });
    $("clear-ab-btn").addEventListener("click", () => {
      state.media.pointA = null;
      state.media.pointB = null;
      state.media.abEnabled = false;
      updateAbUi();
      syncLoopTimer();
    });

    const track = $("progress-track");
    let dragging = false;
    track.addEventListener("pointerdown", (e) => {
      dragging = true;
      track.setPointerCapture(e.pointerId);
      seekFromPointer(e.clientX);
    });
    track.addEventListener("pointermove", (e) => {
      if (dragging) seekFromPointer(e.clientX);
    });
    track.addEventListener("pointerup", () => {
      dragging = false;
    });

    // Modal
    $("modal-close-btn").addEventListener("click", closeUploadModal);
    $("modal-cancel-btn").addEventListener("click", closeUploadModal);
    $("lesson-modal").addEventListener("click", (e) => {
      if (e.target === $("lesson-modal")) closeUploadModal();
    });
    $("lesson-form").addEventListener("submit", handleLessonSubmit);

    // Pre-upload previews
    $("lecture-file-input").addEventListener("change", (e) => {
      const prev = $("lecture-upload-preview");
      prev.pause();
      prev.removeAttribute("src");
      prev.classList.add("hidden");
      const file = e.target.files[0];
      if (isVideoFileObj(file)) {
        const url = URL.createObjectURL(file);
        state.previewUrls.push(url);
        prev.src = url;
        prev.classList.remove("hidden");
      }
    });

    $("audio-file-input").addEventListener("change", (e) => {
      const prevAud = $("audio-upload-preview");
      const prevVid = $("audio-video-upload-preview");
      prevAud.pause();
      prevAud.removeAttribute("src");
      prevAud.classList.add("hidden");
      prevVid.pause();
      prevVid.removeAttribute("src");
      prevVid.classList.add("hidden");
      const file = e.target.files[0];
      if (!file) return;
      const url = URL.createObjectURL(file);
      state.previewUrls.push(url);
      if (isVideoFileObj(file)) {
        prevVid.src = url;
        prevVid.classList.remove("hidden");
      } else if (isAudioFileObj(file)) {
        prevAud.src = url;
        prevAud.classList.remove("hidden");
      }
    });
  }

  async function init() {
    bindEvents();
    try {
      const cfg = await apiFetch("/api/config");
      state.teacherInviteRequired = Boolean(cfg.teacher_invite_required);
      state.storageMode = cfg.storage_mode || "local";
      const hintEl = $("storage-hint");
      if (hintEl) {
        hintEl.textContent =
          state.storageMode === "r2"
            ? "Kho lưu trữ: Cloudflare R2 (hỗ trợ file đến 500 MB)"
            : "Kho lưu trữ: Ổ đĩa máy chủ (hỗ trợ file đến 500 MB)";
        hintEl.classList.remove("hidden");
      }
      syncInviteCodeField();
    } catch (_) {}
    try {
      const data = await apiFetch("/api/auth/me");
      if (data.user) {
        state.user = data.user;
        showAppView();
      } else {
        showAuthView();
      }
    } catch (_) {
      showAuthView();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
