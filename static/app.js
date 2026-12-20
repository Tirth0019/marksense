/* MarkSense: small progressive enhancements. Every page still works without this file. */
(function () {
  "use strict";

  // 1. One tap = one submit. Stops double uploads / double emails on slow mobile connections.
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;  // e.g. the user cancelled a confirm()
    var btn = e.target.querySelector("button:not([type=button])");
    if (btn) setTimeout(function () { btn.disabled = true; }, 0);  // after the form data is collected
  });

  // Coming "Back" from the browser cache must not leave buttons stuck disabled.
  window.addEventListener("pageshow", function (e) {
    if (e.persisted) document.querySelectorAll("button[disabled]").forEach(function (b) { b.disabled = false; });
  });

  // 2. Student search.
  var search = document.querySelector("[data-filter]");
  if (search) {
    var rows = document.querySelectorAll(search.dataset.filter + " tbody tr[data-q]");
    search.addEventListener("input", function () {
      var q = search.value.trim().toLowerCase();
      rows.forEach(function (tr) { tr.hidden = !!q && tr.dataset.q.indexOf(q) < 0; });
    });
  }

  // 2b. Bulk discard: "Select all" ticks every row; the button shows how many are ticked.
  var bulk = document.querySelector("form[data-bulk]");
  if (bulk) {
    var boxes = document.querySelectorAll('input[name=ids][form="bulk-discard"]');
    var all = bulk.querySelector("[data-bulk-all]"), bbtn = bulk.querySelector("[data-bulk-btn]");
    var sync = function () {
      var n = 0; boxes.forEach(function (b) { if (b.checked) n++; });
      bbtn.textContent = n ? "Discard selected (" + n + ")" : "Discard selected";
      bbtn.disabled = !n;
      all.checked = n > 0 && n === boxes.length;
    };
    all.addEventListener("change", function () { boxes.forEach(function (b) { b.checked = all.checked; }); sync(); });
    boxes.forEach(function (b) { b.addEventListener("change", sync); });
    sync();
  }

  // 3. Photo upload: shrink on the phone (the server shrinks to the same size anyway),
  //    then upload with a progress bar. Any failure falls back to the original file.
  var form = document.querySelector("form[data-upload]");
  if (!form || !window.FormData || !window.XMLHttpRequest) return;
  var maxSide = parseInt(form.dataset.maxSide, 10) || 3000;
  var input = form.querySelector("input[data-gallery]") || form.querySelector("input[type=file]");
  var camera = form.querySelector("input[data-camera]");
  var queueNote = form.querySelector("[data-queue]");
  var shots = [];   // photos taken one by one with the camera, kept until Upload
  var label = form.querySelector("[data-file-label]");
  var progress = form.querySelector("[data-progress]");
  var bar = progress && progress.querySelector("i");
  var status = form.querySelector("[data-status]");
  var button = form.querySelector("button");

  function showQueue() {
    var n = shots.length;
    if (!queueNote) return;
    queueNote.hidden = !n;
    queueNote.textContent = n + (n === 1 ? " photo taken" : " photos taken") + ". Take the next sheet, or press Upload and mark.";
  }

  input.addEventListener("change", function () {
    var n = input.files.length;
    if (label) label.textContent = n ? n + (n === 1 ? " photo selected" : " photos selected") : "Or choose photos from the phone";
  });

  if (camera) {
    camera.addEventListener("change", function () {
      if (camera.files.length) shots.push(camera.files[0]);
      camera.value = "";  // ready for the next sheet
      showQueue();
    });
  }

  function shrink(file) {
    if (!window.URL || !document.createElement("canvas").toBlob) {
      return Promise.resolve(file);  // old browser: send as-is (the server still checks the type)
    }
    return new Promise(function (resolve) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        var w = img.naturalWidth, h = img.naturalHeight, long = Math.max(w, h);
        if (long <= maxSide) { URL.revokeObjectURL(url); return resolve(file); }  // small enough: send as-is
        var k = maxSide / long, c = document.createElement("canvas");
        c.width = Math.round(w * k); c.height = Math.round(h * k);
        var ctx = c.getContext("2d");
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(img, 0, 0, c.width, c.height);  // browsers apply EXIF rotation here
        URL.revokeObjectURL(url);
        c.toBlob(function (blob) {
          c.width = c.height = 0;  // free memory before the next photo
          if (!blob || blob.size >= file.size) return resolve(file);
          resolve(new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }));
        }, "image/jpeg", 0.92);
      };
      img.onerror = function () { URL.revokeObjectURL(url); resolve(file); };
      img.src = url;
    });
  }

  function say(msg) { if (status) status.textContent = msg; }

  function isPhoto(file) {  // JPEG or PNG only, same rule as the server (image_io.allowed)
    return /^image\/(jpeg|png)$/.test(file.type) && (/\.(jpe?g|png)$/i.test(file.name) || shots.indexOf(file) >= 0);
  }

  form.addEventListener("submit", function (e) {
    var files = shots.concat(Array.prototype.slice.call(input.files)), out = [], i = 0;
    e.preventDefault();
    if (!files.length) { button.disabled = false; return say("Take or choose at least one photo first."); }
    var bad = files.filter(function (f) { return !isPhoto(f); }).map(function (f) { return f.name; });
    if (bad.length) {
      return say("Only JPEG and PNG photos can be uploaded. Remove: " + bad.join(", ") + ". Nothing was uploaded.");
    }
    button.disabled = true;

    (function next() {  // one at a time keeps memory low on older phones
      if (i < files.length) {
        say("Preparing photo " + (i + 1) + " of " + files.length + "…");
        return shrink(files[i]).then(function (f) { out.push(f); i++; next(); });
      }
      var data = new FormData();
      data.append("test_id", form.elements.test_id.value);
      out.forEach(function (f) { data.append("photos", f, f.name); });

      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action);
      if (progress) progress.hidden = false;
      xhr.upload.onprogress = function (ev) {
        if (!ev.lengthComputable) return;
        var pct = Math.round(ev.loaded / ev.total * 100);
        if (bar) bar.style.width = pct + "%";
        say(pct < 100 ? "Uploading… " + pct + "%" : "Marking " + out.length + (out.length === 1 ? " sheet…" : " sheets…"));
      };
      xhr.onload = function () {
        if (xhr.status < 400) { location.href = xhr.responseURL || location.href; return; }
        var msg = "Upload failed (" + xhr.status + ")";
        try { msg = JSON.parse(xhr.responseText).detail || msg; } catch (_) {}
        say(msg); button.disabled = false; if (progress) progress.hidden = true;
      };
      xhr.onerror = function () {
        say("Connection lost. Check your signal and try again.");
        button.disabled = false; if (progress) progress.hidden = true;
      };
      xhr.send(data);
    })();
  });
})();
