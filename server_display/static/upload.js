/**
 * File upload handling for Chemicals IN/OUT and SDS PDFs
 */
(function() {
  const statusEl = document.getElementById('upload-status');
  let hideTimeout = null;

  function showStatus(message, type, duration = 5000) {
    if (hideTimeout) {
      clearTimeout(hideTimeout);
    }

    statusEl.textContent = message;
    statusEl.className = 'upload-status visible ' + type;

    // Auto-hide after duration for success/error
    if (type !== 'uploading' && duration > 0) {
      hideTimeout = setTimeout(() => {
        statusEl.classList.remove('visible');
      }, duration);
    }
  }

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    return (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
  }

  // Handle video uploads (IN/OUT)
  document.querySelectorAll('.upload-btn input[type="file"]').forEach(input => {
    input.addEventListener('change', async (e) => {
      const file = e.target.files[0];
      if (!file) return;

      const dest = input.dataset.dest || 'Chemicals_IN';
      const destLabel = dest === 'Chemicals_IN' ? 'IN' : 'OUT';

      // Check file size (1 GB limit)
      const maxSize = 1024 * 1024 * 1024;
      if (file.size > maxSize) {
        showStatus(`Fichier trop volumineux (${formatSize(file.size)}, max 1 GB)`, 'error');
        input.value = '';
        return;
      }

      showStatus(`Upload ${destLabel}: ${file.name} (${formatSize(file.size)})...`, 'uploading');

      const formData = new FormData();
      formData.append('file', file);
      formData.append('destination', dest);

      try {
        const res = await fetch('api/upload', {
          method: 'POST',
          body: formData
        });

        const data = await res.json();

        if (data.success) {
          showStatus(`${destLabel}: ${data.filename} (${data.size_mb} MB)`, 'success');
        } else {
          showStatus(`Erreur: ${data.error}`, 'error');
        }
      } catch (err) {
        console.error('Upload error:', err);
        showStatus('Erreur de connexion', 'error');
      }

      // Reset input to allow re-uploading the same file
      input.value = '';
    });
  });

  // Handle SDS PDF uploads (from stats counter button)
  const sdsInput = document.getElementById('sds-upload-input');
  if (sdsInput) {
    sdsInput.addEventListener('change', async (e) => {
      const file = e.target.files[0];
      if (!file) return;

      // Check file extension
      if (!file.name.toLowerCase().endsWith('.pdf')) {
        showStatus('Format invalide: seuls les fichiers PDF sont acceptes', 'error');
        sdsInput.value = '';
        return;
      }

      // Check file size (100 MB limit for SDS)
      const maxSize = 100 * 1024 * 1024;
      if (file.size > maxSize) {
        showStatus(`Fichier trop volumineux (${formatSize(file.size)}, max 100 MB)`, 'error');
        sdsInput.value = '';
        return;
      }

      showStatus(`Analyse SDS: ${file.name}...`, 'uploading');

      const formData = new FormData();
      formData.append('file', file);

      try {
        const res = await fetch('api/upload-sds', {
          method: 'POST',
          body: formData
        });

        const data = await res.json();

        if (data.success) {
          let msg = 'SDS: ';
          if (data.cas_number) {
            msg += data.cas_number;
          } else {
            msg += data.product_name ? data.product_name.substring(0, 25) : data.filename;
          }
          if (data.products_linked > 0) {
            msg += ` - ${data.products_linked} produit(s) lie(s)`;
            // Refresh the search to show updated SDS links
            if (typeof search === 'function') {
              search();
            }
          } else {
            msg += ' - Aucun produit correspondant (SDS sauvegardee)';
          }
          if (data.replaced_existing) {
            msg += ' [maj]';
          }
          showStatus(msg, 'success', 8000);
        } else {
          showStatus(`Erreur SDS: ${data.error}`, 'error', 10000);
        }
      } catch (err) {
        console.error('SDS Upload error:', err);
        showStatus('Erreur de connexion', 'error');
      }

      // Reset input to allow re-uploading the same file
      sdsInput.value = '';
    });
  }

  // Click anywhere on toast to dismiss
  statusEl.addEventListener('click', () => {
    statusEl.classList.remove('visible');
  });
})();
