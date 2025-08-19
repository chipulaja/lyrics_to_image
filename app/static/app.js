const el = (q)=>document.querySelector(q);
let lastPrepFile = null; // keep reference to last selected image for re-prepare with offsets
let useReference = true; // master switch: when false, do not include/reference any image on Generate

const api = {
  async generate(formData){
    const r = await fetch('/api/generate', { method:'POST', body: formData });
    if(!r.ok) throw new Error('Failed to start');
    return r.json();
  },
  async job(jobId){
    const r = await fetch(`/api/job/${jobId}`);
    return r.json();
  },
  async history(){
    const r = await fetch('/api/history');
    return r.json();
  },
  async historyDetail(jobId){
    const r = await fetch(`/api/history/${jobId}`);
    if(!r.ok){
      const txt = await r.text();
      throw new Error('Failed to fetch history: '+txt);
    }
    return r.json();
  },
  async prepareReference(formData){
    const r = await fetch('/api/prepare_reference', { method:'POST', body: formData });
    if(!r.ok){
      const txt = await r.text();
      throw new Error('Prepare failed: '+txt);
    }
    return r.json();
  },
  async getSystemPrompt(){
    const r = await fetch('/api/system_prompt');
    if(!r.ok) throw new Error('Failed to get system prompt');
    return r.json();
  },
  async setSystemPrompt(prompt){
    const fd = new FormData();
    fd.append('prompt', prompt ?? '');
    const r = await fetch('/api/system_prompt', { method:'POST', body: fd });
    if(!r.ok){
      const txt = await r.text();
      throw new Error('Failed to save: '+txt);
    }
    return r.json();
  },
  async render(formData){
    const r = await fetch('/api/render', { method:'POST', body: formData });
    if(!r.ok){
      const txt = await r.text();
      throw new Error('Render failed: '+txt);
    }
    return r.json();
  }
};

function setProgress(pct, msg){
  const bar = el('#progress-bar');
  const text = el('#progress-text');
  bar.style.width = `${Math.max(1, Math.floor(pct*100))}%`;
  text.textContent = msg || '';
}

function disableGenerate(disabled){
  el('#btn-generate').disabled = disabled;
}

async function pollJob(jobId){
  let done=false;
  while(!done){
    const job = await api.job(jobId);
    if(job.error){ break; }
    setProgress(job.progress || 0, job.message || '');
    // Live update results while running
    try{
      if(job.prompts){
        const results = el('#results');
        results.classList.remove('hidden');
        el('#prompts').textContent = JSON.stringify(job.prompts||[], null, 2);
      }
      if(Array.isArray(job.images) && job.images.length){
        const results = el('#results');
        const imagesEl = el('#images');
        results.classList.remove('hidden');
        const existing = new Set([...imagesEl.querySelectorAll('img')].map(img => img.getAttribute('data-fn')));
        const display = job.images.filter(fn => !/^ComfyUI_temp_/i.test(fn));
        display.forEach(fn=>{
          if(!existing.has(fn)){
            const img = document.createElement('img');
            img.src = `/api/image/${jobId}/${encodeURIComponent(fn)}`;
            img.setAttribute('data-fn', fn);
            imagesEl.appendChild(img);
          }
        });
      }
    }catch(e){ /* ignore */ }
    if(job.status === 'completed' || job.status === 'failed'){
      done = true;
      renderResults(jobId, job);
      disableGenerate(false);
      break;
    }
    await new Promise(r=>setTimeout(r, 1200));
  }
}

function renderResults(jobId, job){
  const results = el('#results');
  const images = el('#images');
  const prompts = el('#prompts');
  results.classList.remove('hidden');
  images.innerHTML = '';
  (job.images||[]).filter(fn => !/^ComfyUI_temp_/i.test(fn)).forEach(fn=>{
    const img = document.createElement('img');
    img.src = `/api/image/${jobId}/${encodeURIComponent(fn)}`;
    images.appendChild(img);
  });
  prompts.textContent = JSON.stringify(job.prompts||[], null, 2);
  loadHistory();
}

async function loadHistory(){
  const list = await api.history();
  const container = el('#history');
  container.innerHTML = '';
  list.forEach(item=>{
    const div = document.createElement('div');
    div.className = 'history-item';
    const dt = new Date(item.created_at*1000).toLocaleString();
    const imgsCount = (item.images||[]).filter(fn => !/^ComfyUI_temp_/i.test(fn)).length;
    div.innerHTML = `<div><strong>${item.job_id}</strong></div>
      <div class="small">${dt} • prompts: ${item.num_prompts} • images: ${imgsCount}</div>`;
    div.setAttribute('data-job-id', item.job_id);
    div.addEventListener('click', ()=>openHistoryModal(item.job_id));
    container.appendChild(div);
  });
}

// Open History Detail modal for a specific job
async function openHistoryModal(jobId){
  try{
    const data = await api.historyDetail(jobId);
    const hModal = el('#history-modal');
    const hPrompts = el('#history-prompts');
    const hReq = el('#history-request');
    const hLyrics = el('#history-lyrics');
    const hMeta = el('#history-meta');
    const hImages = el('#history-images');
    const createdAt = data.created_at ? new Date(data.created_at*1000).toLocaleString() : '';
    hMeta.textContent = `${data.job_id || jobId} • ${createdAt} • prompts: ${data.num_prompts ?? (data.prompts?.length||0)}`;
    // Fill request & lyrics
    const req = data.request || {};
    hReq.textContent = JSON.stringify(req, null, 2);
    hLyrics.value = (req.lyrics || '');
    // Fill prompts JSON
    const prompts = Array.isArray(data.prompts) ? data.prompts : [];
    hPrompts.value = JSON.stringify(prompts, null, 2);
    // Fill images strip
    if(hImages){
      hImages.innerHTML = '';
      const imgs = Array.isArray(data.images) ? data.images.filter(fn => !/^ComfyUI_temp_/i.test(fn)) : [];
      imgs.forEach(fn => {
        const img = document.createElement('img');
        img.src = `/api/image/${data.job_id}/${encodeURIComponent(fn)}`;
        img.alt = fn;
        img.setAttribute('data-fn', fn);
        hImages.appendChild(img);
      });
    }
    hModal.setAttribute('data-job-id', jobId);
    hModal.classList.remove('hidden');
    document.body.classList.add('modal-open');
  }catch(e){
    alert(e.message || 'Failed to open history');
  }
}

function init(){
  el('#lm-url').textContent = (window.LM_STUDIO_BASE_URL || 'http://127.0.0.1:1234/v1');
  loadHistory();
  const form = el('#gen-form');
  form.addEventListener('submit', async (e)=>{
    e.preventDefault();
    disableGenerate(true);
    el('#results').classList.add('hidden');
    el('#progress').classList.remove('hidden');
    setProgress(0.02, 'Starting...');

    const fd = new FormData();
    fd.append('lyrics', el('#lyrics').value.trim());
    fd.append('dimension', el('#dimension').value);
    const w = el('#width').value; const h = el('#height').value;
    if(w) fd.append('width', w);
    if(h) fd.append('height', h);
    const actor = el('#actor').value.trim(); if(actor) fd.append('actor', actor);
    const concept = el('#concept').value.trim(); if(concept) fd.append('concept', concept);
    const sampler = el('#sampler').value.trim(); if(sampler) fd.append('sampler', sampler);
    const seed = el('#seed').value.trim(); if(seed) fd.append('seed', seed);
    const steps = el('#steps').value.trim(); if(steps) fd.append('steps', steps);
    const cfg = el('#cfg').value.trim(); if(cfg) fd.append('cfg', cfg);
    const wfSel = el('#workflow'); if(wfSel && wfSel.value){ fd.append('workflow', wfSel.value); }
    // include current prepared offsets so backend can persist into request.json
    const ox0 = el('#prepared_offset_x');
    const oy0 = el('#prepared_offset_y');
    if(ox0) fd.append('prepared_offset_x', (ox0.value||'0'));
    if(oy0) fd.append('prepared_offset_y', (oy0.value||'0'));

    // Prefer prepared reference; if not available but a prep image is chosen (or lastPrepFile from history), auto-prepare now
    let prepared = el('#prepared_ref')?.value;
    if(!prepared && useReference){
      const imgFile = el('#prep_image').files[0] || lastPrepFile;
      if(imgFile){
        const pfd = new FormData();
        pfd.append('image', imgFile);
        pfd.append('dimension', el('#dimension').value);
        const w2 = el('#width').value; const h2 = el('#height').value;
        if(w2) pfd.append('width', w2);
        if(h2) pfd.append('height', h2);
        const ox = parseInt(el('#prepared_offset_x').value||'0',10);
        const oy = parseInt(el('#prepared_offset_y').value||'0',10);
        pfd.append('offset_x', ox);
        pfd.append('offset_y', oy);
        try{
          const res = await api.prepareReference(pfd);
          prepared = res.filename;
          // also update UI preview state
          el('#prepared_ref').value = res.filename;
          el('#prepared_size').textContent = `${res.width}×${res.height}`;
          el('#prepared_img').src = res.url;
          el('#prepared_preview').classList.remove('hidden');
        }catch(err){
          alert('Prepare failed before generate: '+(err.message||''));
          disableGenerate(false);
          return;
        }
      }
    }
    if(prepared){ fd.append('prepared_ref', prepared); }

    try{
      const { job_id } = await api.generate(fd);
      pollJob(job_id);
    }catch(err){
      alert('Failed to start: '+err.message);
      disableGenerate(false);
    }
  });

  // Prepare Reference handlers
  const btnPrepare = el('#btn-prepare');
  const btnClear = el('#btn-clear-prepared');
  if(btnPrepare){
    btnPrepare.addEventListener('click', async ()=>{
      const imgFile = el('#prep_image').files[0] || lastPrepFile;
      if(!imgFile){ alert('Please choose an image to prepare (or load one from History).'); return; }
      lastPrepFile = imgFile;
      useReference = true; // user is explicitly preparing; ensure reference is used
      btnPrepare.disabled = true;
      try{
        const pfd = new FormData();
        pfd.append('image', imgFile);
        pfd.append('dimension', el('#dimension').value);
        const w2 = el('#width').value; const h2 = el('#height').value;
        if(w2) pfd.append('width', w2);
        if(h2) pfd.append('height', h2);
        const ox = parseInt(el('#prepared_offset_x').value||'0',10);
        const oy = parseInt(el('#prepared_offset_y').value||'0',10);
        pfd.append('offset_x', ox);
        pfd.append('offset_y', oy);
        const res = await api.prepareReference(pfd);
        // save hidden field & preview
        el('#prepared_ref').value = res.filename;
        const prev = el('#prepared_preview');
        el('#prepared_size').textContent = `${res.width}×${res.height}`;
        const img = el('#prepared_img');
        img.src = res.url;
        prev.classList.remove('hidden');
      }catch(err){
        alert(err.message || 'Prepare failed');
      }finally{
        btnPrepare.disabled = false;
      }
    });
  }
  if(btnClear){
    btnClear.addEventListener('click', ()=>{
      const prev = el('#prepared_preview');
      el('#prepared_ref').value = '';
      el('#prepared_img').src = '';
      el('#prepared_size').textContent = '';
      el('#prepared_offset_x').value = '0';
      el('#prepared_offset_y').value = '0';
      prev.classList.add('hidden');
      // Fully cancel reference usage
      try{ el('#prep_image').value = ''; }catch(_){}
      lastPrepFile = null;
      useReference = false;
    });
  }

  // Show/Hide preview toggle
  const toggle = el('#toggle-prepared');
  if(toggle){
    toggle.addEventListener('change', ()=>{
      const prev = el('#prepared_preview');
      if(toggle.checked){ prev.classList.remove('hidden'); }
      else { prev.classList.add('hidden'); }
    });
  }

  // Nudge buttons adjust offsets and re-prepare
  const nudge = async (dx, dy)=>{
    const file = lastPrepFile || el('#prep_image').files[0];
    if(!file){ alert('Please choose an image first.'); return; }
    const oxEl = el('#prepared_offset_x');
    const oyEl = el('#prepared_offset_y');
    const nx = (parseInt(oxEl.value||'0',10) + dx);
    const ny = (parseInt(oyEl.value||'0',10) + dy);
    oxEl.value = String(nx);
    oyEl.value = String(ny);
    const pfd = new FormData();
    pfd.append('image', file);
    pfd.append('dimension', el('#dimension').value);
    const w2 = el('#width').value; const h2 = el('#height').value;
    if(w2) pfd.append('width', w2);
    if(h2) pfd.append('height', h2);
    pfd.append('offset_x', nx);
    pfd.append('offset_y', ny);
    const res = await api.prepareReference(pfd);
    el('#prepared_ref').value = res.filename;
    el('#prepared_size').textContent = `${res.width}×${res.height}`;
    el('#prepared_img').src = res.url;
    el('#prepared_preview').classList.remove('hidden');
  };
  const btnL = el('#nudge-left');
  const btnR = el('#nudge-right');
  const btnU = el('#nudge-up');
  const btnD = el('#nudge-down');
  if(btnL) btnL.addEventListener('click', ()=>nudge(-10,0));
  if(btnR) btnR.addEventListener('click', ()=>nudge(10,0));
  if(btnU) btnU.addEventListener('click', ()=>nudge(0,-10));
  if(btnD) btnD.addEventListener('click', ()=>nudge(0,10));
  // Drag-to-adjust disabled by request; use nudge buttons only.

  // Lightbox for result images
  const lightbox = el('#lightbox');
  const lbImg = el('#lb-img');
  const lbClose = el('#lb-close');
  const lbPrev = el('#lb-prev');
  const lbNext = el('#lb-next');
  let lbList = [];
  let lbIndex = 0;

  const openLB = (list, index)=>{
    lbList = Array.isArray(list) ? list : [];
    lbIndex = Math.max(0, Math.min(index||0, lbList.length-1));
    if(lbList.length){
      lbImg.src = lbList[lbIndex];
      lightbox.classList.remove('hidden');
    }
  };
  const closeLB = ()=>{ if(lightbox) lightbox.classList.add('hidden'); };
  const nextLB = ()=>{ if(lbList.length){ lbIndex = (lbIndex+1)%lbList.length; lbImg.src = lbList[lbIndex]; } };
  const prevLB = ()=>{ if(lbList.length){ lbIndex = (lbIndex-1+lbList.length)%lbList.length; lbImg.src = lbList[lbIndex]; } };

  const imagesContainer = el('#images');
  if(imagesContainer){
    imagesContainer.addEventListener('click', (e)=>{
      const img = e.target.closest('img');
      if(!img) return;
      const imgs = [...imagesContainer.querySelectorAll('img')];
      const list = imgs.map(i=>i.src);
      const idx = imgs.indexOf(img);
      openLB(list, idx);
    });
  }
  if(lightbox){
    lightbox.addEventListener('click', (e)=>{ if(e.target === lightbox) closeLB(); });
  }
  if(lbClose) lbClose.addEventListener('click', closeLB);
  if(lbPrev) lbPrev.addEventListener('click', prevLB);
  if(lbNext) lbNext.addEventListener('click', nextLB);

  // System Prompt modal handlers
  const btnEditSystem = el('#btn-edit-system');
  const modal = el('#system-modal');
  const txt = el('#system-text');
  const btnSave = el('#system-save');
  const btnCancel = el('#system-cancel');
  const btnReset = el('#system-reset-default');
  const btnClose = el('#system-close');
  const btnLoadDefault = el('#system-load-default');

  const openModal = ()=>{ modal.classList.remove('hidden'); document.body.classList.add('modal-open'); };
  const closeModal = ()=>{ modal.classList.add('hidden'); document.body.classList.remove('modal-open'); };

  if(btnEditSystem){
    btnEditSystem.addEventListener('click', async ()=>{
      try{
        const data = await api.getSystemPrompt();
        txt.value = data.is_custom ? (data.prompt||'') : '';
        if(data.default_prompt){ txt.placeholder = data.default_prompt; }
        openModal();
      }catch(e){
        alert(e.message||'Failed to load system prompt');
      }
    });
  }
  if(btnCancel){ btnCancel.addEventListener('click', closeModal); }
  if(btnClose){ btnClose.addEventListener('click', closeModal); }
  if(btnSave){
    btnSave.addEventListener('click', async ()=>{
      try{
        // confirmation warning
        const proceed = confirm('Changing PROMPT_SYSTEM may affect output quality/stability. Continue to save?');
        if(!proceed) return;
        await api.setSystemPrompt((txt.value||'').trim());
        closeModal();
      }catch(e){ alert(e.message||'Failed to save'); }
    });
  }
  if(btnReset){
    btnReset.addEventListener('click', async ()=>{
      try{
        await api.setSystemPrompt(''); // reset to default on server
        // reload placeholder/default text
        const data = await api.getSystemPrompt();
        txt.value = '';
        if(data.default_prompt){ txt.placeholder = data.default_prompt; }
        closeModal();
      }catch(e){ alert(e.message||'Failed to reset'); }
    });
  }
  if(btnLoadDefault){
    btnLoadDefault.addEventListener('click', async ()=>{
      try{
        const data = await api.getSystemPrompt();
        txt.value = data.default_prompt || '';
      }catch(e){ alert(e.message||'Failed to load default'); }
    });
  }
  // Close when clicking outside dialog
  if(modal){
    modal.addEventListener('click', (ev)=>{
      if(ev.target === modal){ closeModal(); }
    });
  }

  // History Detail modal handlers
  const hModal = el('#history-modal');
  const hClose = el('#history-close');
  const hCancel = el('#history-cancel');
  const hLoad = el('#history-load');
  const hRender = el('#history-render');

  const closeHModal = ()=>{ if(hModal) { hModal.classList.add('hidden'); document.body.classList.remove('modal-open'); } };

  if(hClose) hClose.addEventListener('click', closeHModal);
  if(hCancel) hCancel.addEventListener('click', closeHModal);
  if(hModal){
    hModal.addEventListener('click', (ev)=>{ if(ev.target === hModal){ closeHModal(); } });
  }

  if(hLoad){
    hLoad.addEventListener('click', ()=>{
      try{
        const reqTxt = (el('#history-request')?.textContent||'').trim();
        const req = reqTxt ? JSON.parse(reqTxt) : {};
        if(req.dimension){ el('#dimension').value = req.dimension; }
        if(req.width != null){ el('#width').value = req.width; } else { el('#width').value=''; }
        if(req.height != null){ el('#height').value = req.height; } else { el('#height').value=''; }
        if(req.actor != null){ el('#actor').value = req.actor || ''; }
        if(req.concept != null){ el('#concept').value = req.concept || ''; }
        if(req.sampler != null){ el('#sampler').value = req.sampler || ''; }
        if(req.seed != null){ el('#seed').value = req.seed; } else { el('#seed').value=''; }
        if(req.steps != null){ el('#steps').value = req.steps; } else { el('#steps').value=''; }
        if(req.cfg != null){ el('#cfg').value = req.cfg; } else { el('#cfg').value=''; }
        // Restore workflow selection (default base)
        try{
          const wf = (req.workflow||'').toString().toLowerCase();
          const wfVal = wf.startsWith('krea') ? 'krea' : 'base';
          const wfSel = el('#workflow'); if(wfSel){ wfSel.value = wfVal; }
        }catch(_e){}
        const lyricsVal = el('#history-lyrics')?.value || '';
        el('#lyrics').value = lyricsVal;
        // Restore prepared reference preview if exists in history request
        const pref = req.prepared_ref;
        const ox = parseInt(req.prepared_offset_x ?? 0, 10);
        const oy = parseInt(req.prepared_offset_y ?? 0, 10);
        const prev = el('#prepared_preview');
        if(pref){
          const url = `/api/prepared/${encodeURIComponent(pref)}`;
          el('#prepared_ref').value = pref;
          el('#prepared_offset_x').value = String(ox);
          el('#prepared_offset_y').value = String(oy);
          const img = el('#prepared_img');
          img.onload = ()=>{
            el('#prepared_size').textContent = `${img.naturalWidth}×${img.naturalHeight}`;
          };
          // If prepared file is missing (old run cleaned up), fallback to raw job image
          img.onerror = ()=>{
            try{
              const refFn = req.reference_filename;
              const hModal = document.querySelector('#history-modal');
              const jobId = hModal ? hModal.getAttribute('data-job-id') : '';
              if(refFn && jobId){
                const rawUrl = `/api/image/${encodeURIComponent(jobId)}/${encodeURIComponent(refFn)}`;
                img.onerror = null; // prevent loop
                img.src = rawUrl;
                // also clear prepared_ref since this is raw
                el('#prepared_ref').value = '';
                el('#prepared_offset_x').value = '0';
                el('#prepared_offset_y').value = '0';
                // Prefetch into lastPrepFile for quick prepare
                fetch(rawUrl)
                  .then(r=>r.blob())
                  .then(b=>{ try { lastPrepFile = new File([b], refFn.replace(/^ref_/,'') || 'history_ref.png', { type: b.type||'image/png' }); } catch(_e){ lastPrepFile = b; } })
                  .catch(()=>{});
              }
            }catch(_e){ /* ignore */ }
          };
          img.src = url;
          if(prev) prev.classList.remove('hidden');
          useReference = true;
        } else {
          // Fallback: if the original run used a raw reference (not prepared), show it and make it available for Prepare
          const refFn = req.reference_filename;
          const hModal = document.querySelector('#history-modal');
          const jobId = hModal ? hModal.getAttribute('data-job-id') : '';
          if(refFn && jobId){
            const url = `/api/image/${encodeURIComponent(jobId)}/${encodeURIComponent(refFn)}`;
            const img = el('#prepared_img');
            img.onload = ()=>{
              el('#prepared_size').textContent = `${img.naturalWidth}×${img.naturalHeight}`;
            };
            img.src = url;
            // Not a prepared image; clear prepared_ref but keep preview visible
            el('#prepared_ref').value = '';
            el('#prepared_offset_x').value = '0';
            el('#prepared_offset_y').value = '0';
            if(prev) prev.classList.remove('hidden');
            // Prefetch as File so user can Prepare/Nudge without re-uploading
            fetch(url)
              .then(r=>r.blob())
              .then(b=>{ try { lastPrepFile = new File([b], refFn.replace(/^ref_/,'') || 'history_ref.png', { type: b.type||'image/png' }); } catch(_e){ lastPrepFile = b; } })
              .catch(()=>{});
            useReference = true;
          } else {
            // clear preview if not available
            el('#prepared_ref').value = '';
            el('#prepared_img').src = '';
            el('#prepared_size').textContent = '';
            el('#prepared_offset_x').value = '0';
            el('#prepared_offset_y').value = '0';
            if(prev) prev.classList.add('hidden');
            useReference = false;
          }
        }
        closeHModal();
      }catch(e){ alert('Failed to load to UI'); }
    });
  }

  if(hRender){
    hRender.addEventListener('click', async ()=>{
      try{
        const txt = (el('#history-prompts')?.value||'').trim();
        const arr = txt ? JSON.parse(txt) : [];
        if(!Array.isArray(arr) || arr.length===0){ alert('Prompts JSON must be a non-empty array'); return; }
        const fd = new FormData();
        fd.append('prompts_json', JSON.stringify(arr));
        const dim = el('#dimension').value; if(dim) fd.append('dimension', dim);
        const w = el('#width').value; const h = el('#height').value; if(w) fd.append('width', w); if(h) fd.append('height', h);
        const sampler = el('#sampler').value.trim(); if(sampler) fd.append('sampler', sampler);
        const seed = el('#seed').value.trim(); if(seed) fd.append('seed', seed);
        const steps = el('#steps').value.trim(); if(steps) fd.append('steps', steps);
        const cfg = el('#cfg').value.trim(); if(cfg) fd.append('cfg', cfg);
        const wfSel = el('#workflow'); if(wfSel && wfSel.value){ fd.append('workflow', wfSel.value); }

        // Prepare UI & start
        el('#results').classList.add('hidden');
        el('#progress').classList.remove('hidden');
        setProgress(0.02, 'Starting render...');
        const { job_id } = await api.render(fd);
        closeHModal();
        disableGenerate(true);
        pollJob(job_id);
      }catch(e){ alert(e.message || 'Failed to render'); }
    });
  }
  // Close on Escape; Lightbox navigation with arrows
  document.addEventListener('keydown', (ev)=>{
    const modalOpen = modal && !modal.classList.contains('hidden');
    const hModalOpen = hModal && !hModal.classList.contains('hidden');
    const lbOpen = lightbox && !lightbox.classList.contains('hidden');
    if(ev.key === 'Escape'){
      if(lbOpen){ closeLB(); return; }
      if(hModalOpen){ hModal.classList.add('hidden'); return; }
      if(modalOpen){ closeModal(); return; }
    }
    if(lbOpen){
      if(ev.key === 'ArrowRight'){ nextLB(); }
      else if(ev.key === 'ArrowLeft'){ prevLB(); }
    }
  });
}

document.addEventListener('DOMContentLoaded', init);
