/* Member registration UX: conditional fields, image resizing, previews and
 * submit safety. Loaded externally so the CSP nonce on the script tag
 * authorises it. No inline event handlers are used.
 */
(function () {
  "use strict";

  var MAX_SOURCE_BYTES = 20 * 1024 * 1024;
  var MAX_STORED_BYTES = 5 * 1024 * 1024;
  var TARGET_BYTES = 2 * 1024 * 1024;
  var MAX_IMAGE_EDGE = 1600;
  var IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];

  function formatBytes(bytes) {
    if (!bytes) { return "0 KB"; }
    if (bytes < 1024 * 1024) { return Math.round(bytes / 1024) + " KB"; }
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function fireChange(element) {
    if (!element || !element.dispatchEvent) { return; }
    if (typeof Event === "function") {
      element.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    var event = document.createEvent("HTMLEvents");
    event.initEvent("change", true, true);
    element.dispatchEvent(event);
  }

  function setHidden(element, hidden) {
    if (!element) { return; }
    if (element.classList) { element.classList.toggle("is-hidden", !!hidden); }
    else { element.style.display = hidden ? "none" : ""; }
  }

  function rowFor(input) {
    return input && input.closest ? input.closest("p") : null;
  }

  function clearValue(input) {
    if (!input) { return; }
    input.value = "";
    fireChange(input);
  }

  function setCustomValidity(input, message) {
    if (input && typeof input.setCustomValidity === "function") {
      input.setCustomValidity(message || "");
    }
  }

  /* Decode locally and store a compact JPEG. The same limits are enforced on
   * the server, so this is an upload-size optimisation, not the only guard. */
  function prepareImage(file, onDone) {
    var sourceBytes = file.size || 0;
    if (!file || !window.URL || !window.URL.createObjectURL || typeof Image === "undefined") {
      onDone(file, "", "");
      return;
    }
    var url = window.URL.createObjectURL(file);
    var image = new Image();

    function finish(original, note, error) {
      window.URL.revokeObjectURL(url);
      onDone(original, note || "", error || "");
    }

    image.onload = function () {
      var width = image.naturalWidth || image.width;
      var height = image.naturalHeight || image.height;
      if (!width || !height || (sourceBytes <= TARGET_BYTES && Math.max(width, height) <= MAX_IMAGE_EDGE)) {
        finish(file, "", "");
        return;
      }

      var scale = Math.min(1, MAX_IMAGE_EDGE / Math.max(width, height));
      var attempt = 0;

      function encode() {
        var canvas = document.createElement("canvas");
        var context = canvas.getContext && canvas.getContext("2d");
        if (!context || !canvas.toBlob) {
          finish(file, "", "");
          return;
        }
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        context.fillStyle = "#ffffff";
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.drawImage(image, 0, 0, canvas.width, canvas.height);

        canvas.toBlob(function (blob) {
          if (!blob) {
            finish(file, "", "");
            return;
          }
          if ((blob.size <= TARGET_BYTES || attempt >= 7) && blob.size <= MAX_STORED_BYTES) {
            var stem = (file.name || "image").replace(/\.[^.]+$/, "") || "image";
            var reduced;
            try {
              reduced = new File([blob], stem + ".jpg", { type: "image/jpeg", lastModified: Date.now() });
            } catch (ignored) {
              finish(file, "", "");
              return;
            }
            finish(reduced, "Reduced from " + formatBytes(sourceBytes) + " to " + formatBytes(blob.size) + ".", "");
            return;
          }
          attempt += 1;
          scale *= 0.82;
          encode();
        }, "image/jpeg", Math.max(45, 85 - attempt * 6));
      }

      encode();
    };
    image.onerror = function () { finish(file, "", ""); };
    image.src = url;
  }

  function replaceInputFile(input, file) {
    if (typeof DataTransfer === "undefined") { return false; }
    try {
      var transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      return true;
    } catch (ignored) {
      return false;
    }
  }

  function addImagePreview(form, state) {
    var previews = form.querySelectorAll("[data-upload-preview]");
    Array.prototype.forEach.call(previews, function (preview) {
      var input = document.getElementById(preview.getAttribute("data-input-id"));
      if (!input) { return; }

      var actions = preview.nextElementSibling &&
        preview.nextElementSibling.className &&
        preview.nextElementSibling.className.indexOf("upload-actions") !== -1
        ? preview.nextElementSibling : null;
      var status = actions ? actions.querySelector("[data-upload-status]") : null;
      var originalHTML = preview.innerHTML;
      var objectUrl = null;
      var clearCheckbox = document.getElementById(input.id + "-clear");
      var clearLabel = clearCheckbox && clearCheckbox.closest ? clearCheckbox.closest("label") : null;
      var selection = 0;

      function setStatus(message) {
        if (status) { status.textContent = message || ""; }
      }

      function releaseObjectUrl() {
        if (objectUrl && window.URL && window.URL.revokeObjectURL) {
          window.URL.revokeObjectURL(objectUrl);
        }
        objectUrl = null;
      }

      function restoreOriginal() {
        releaseObjectUrl();
        preview.innerHTML = originalHTML;
      }

      function showPreview(file) {
        releaseObjectUrl();
        preview.innerHTML = "";
        if (!file || !window.URL || !window.URL.createObjectURL) {
          preview.innerHTML = originalHTML;
          return;
        }
        var image = document.createElement("img");
        objectUrl = window.URL.createObjectURL(file);
        image.src = objectUrl;
        image.alt = "Selected " + (input.getAttribute("name") || "image");
        preview.appendChild(image);
      }

      function reject(message) {
        setCustomValidity(input, message);
        restoreOriginal();
        setStatus(message);
      }

      if (clearCheckbox && clearLabel) { clearLabel.classList.add("is-hidden"); }

      input.addEventListener("change", function () {
        var file = input.files && input.files[0];
        var currentSelection = ++selection;
        if (!file) {
          restoreOriginal();
          setCustomValidity(input);
          setStatus("");
          return;
        }
        if (input.accept && IMAGE_TYPES.indexOf(file.type) === -1) {
          reject("Choose a JPEG, PNG or WebP image.");
          return;
        }
        if (file.size > MAX_SOURCE_BYTES) {
          reject("Image must be 20 MB or smaller before it can be reduced.");
          return;
        }
        if (clearCheckbox) {
          clearCheckbox.checked = false;
        }
        setCustomValidity(input);
        setStatus("Checking image size…");
        state.begin();
        prepareImage(file, function (prepared, note, error) {
          if (currentSelection !== selection) {
            state.done();
            return;
          }
          if (error) {
            reject(error);
          } else {
            if (prepared !== file && !replaceInputFile(input, prepared)) {
              note = "Large image will be reduced when it is saved.";
            }
            if (prepared !== file && input.files && input.files[0] === prepared) {
              file = prepared;
            }
            setCustomValidity(input);
            showPreview(file);
            setStatus(note || ("Ready to upload: " + file.name));
          }
          state.done();
        });
      });

      input.addEventListener("input", function () { setCustomValidity(input); });

      if (clearCheckbox) {
        clearCheckbox.addEventListener("change", function () {
          selection += 1;
          if (clearCheckbox.checked) {
            releaseObjectUrl();
            preview.innerHTML = "";
            input.value = "";
            setStatus("This file will be removed when you save.");
          } else {
            restoreOriginal();
            setStatus("");
          }
        });
      }

      if (actions) {
        Array.prototype.forEach.call(actions.querySelectorAll("[data-upload-action]"), function (button) {
          button.addEventListener("click", function () {
            if (button.getAttribute("data-upload-action") === "replace") {
              input.click();
              return;
            }
            if (clearCheckbox) {
              clearCheckbox.checked = true;
              fireChange(clearCheckbox);
            } else {
              input.value = "";
              releaseObjectUrl();
              preview.innerHTML = "";
            }
            setStatus("This file will be removed when you save.");
          });
        });
      }

      window.addEventListener("beforeunload", releaseObjectUrl);
    });
  }

  function addConditionalFields(form) {
    var overrideNumber = form.elements["override_membership_number"];
    var membershipNumber = form.elements["membership_number"];
    if (overrideNumber && membershipNumber) {
      function syncMembershipOverride() {
        membershipNumber.readOnly = !overrideNumber.checked;
      }
      overrideNumber.addEventListener("change", syncMembershipOverride);
      syncMembershipOverride();
    }

    var relationship = form.elements["nok_relationship"];
    var customRelationship = form.elements["nok_relationship_other"];
    if (relationship && customRelationship) {
      var customRow = customRelationship.closest("[data-nok-custom]") || rowFor(customRelationship);
      function syncRelationship() {
        var isOther = relationship.value === "other";
        setHidden(customRow, !isOther);
        customRelationship.required = isOther;
        if (!isOther) { clearValue(customRelationship); }
        setCustomValidity(customRelationship);
      }
      relationship.addEventListener("change", syncRelationship);
      customRelationship.addEventListener("input", function () {
        setCustomValidity(customRelationship);
      });
      syncRelationship();
    }

    var crop = form.elements["farm-crop"];
    var season = form.elements["farm-season"];
    if (crop && season) {
      var seasonRow = rowFor(season);
      var previousCrop = crop.value;
      function syncSeason() {
        var selected = !!crop.value;
        setHidden(seasonRow, !selected);
        season.required = selected;
        if (crop.value !== previousCrop) {
          clearValue(season);
          previousCrop = crop.value;
        }
        setCustomValidity(season);
      }
      crop.addEventListener("change", syncSeason);
      season.addEventListener("input", function () { setCustomValidity(season); });
      syncSeason();
    }
  }

  function activeSubmitter(form) {
    var active = document.activeElement;
    if (active && form.contains(active) && (active.type === "submit" || active.tagName === "BUTTON")) {
      return active;
    }
    return form.querySelector('button[type="submit"], input[type="submit"]');
  }

  function createState() {
    var pending = 0;
    var ready = null;
    return {
      begin: function () { pending += 1; },
      done: function () {
        pending = Math.max(0, pending - 1);
        if (!pending && ready) {
          var callback = ready;
          ready = null;
          callback();
        }
      },
      busy: function () { return pending > 0; },
      whenReady: function (callback) {
        ready = callback;
        if (!pending && ready) {
          var current = ready;
          ready = null;
          current();
        }
      },
    };
  }

  function addSubmitSafety(form, state) {
    var status = form.querySelector("[data-form-status]");
    var dirty = false;
    var submitted = false;
    var resubmitting = false;

    function setStatus(message) {
      if (status) { status.textContent = message || ""; }
    }

    function markDirty() { dirty = true; }

    form.addEventListener("input", markDirty);
    form.addEventListener("change", markDirty);

    form.addEventListener("submit", function (event) {
      if (state.busy() && !resubmitting) {
        // Keep the selected submitter (Save and add another) for the retry.
        var submitter = event.submitter || activeSubmitter(form);
        event.preventDefault();
        setStatus("Preparing images…");
        state.whenReady(function () {
          resubmitting = true;
          setStatus("Uploading and saving…");
          if (form.requestSubmit && submitter && form.contains(submitter)) {
            form.requestSubmit(submitter);
          } else {
            form.submit();
          }
        });
        return;
      }
      submitted = true;
      setStatus("Uploading and saving…");
    });

    window.addEventListener("beforeunload", function (event) {
      if (!dirty || submitted) { return; }
      event.preventDefault();
      event.returnValue = "";
    });

    window.addEventListener("pageshow", function (event) {
      if (!event.persisted) { return; }
      submitted = false;
      resubmitting = false;
      setStatus("");
    });

    window.addEventListener("offline", function () {
      setStatus("You are offline. Check your connection before saving.");
    });
    window.addEventListener("online", function () {
      setStatus("Connection restored.");
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-member-form]"), function (form) {
    var state = createState();
    addConditionalFields(form);
    addImagePreview(form, state);
    addSubmitSafety(form, state);
  });
})();
