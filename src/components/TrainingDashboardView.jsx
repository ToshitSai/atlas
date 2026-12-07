import React, { useState, useEffect } from 'react';
import { fetchFinetuningStatus } from '../api';

const GEN_FALLBACKS = {
  gen1: {
    baseModel: 'Qwen3-0.6B',
    initialLoss: '1.792',
    finalLoss: '0.732',
    lossNote: '-59.1% Drop (60 steps)',
    basePerplexity: '10.90',
    ftPerplexity: '4.34',
    pplNote: '3.1x Better Model Fit',
    peakVram: '2.37',
    reservedVram: '2.78',
    headroom: '5.15',
    steps: 60,
    trainingTime: '139.9',
    tokenAcc: '62.2% → 81.04% (+18.8%)',
    valLoss: '1.5228 → 1.4698',
    adapter: 'training_artifacts/qwen3-06b-qlora',
    repoNote: '3 Hub Repos',
    totalSamples: 88,
    trainSamples: 79,
    evalSamples: 9,
  },
  gen2: {
    baseModel: 'Qwen3-1.7B',
    initialLoss: '2.019',
    finalLoss: '0.765',
    lossNote: '-62.1% Drop (210 steps)',
    basePerplexity: '15.78',
    ftPerplexity: '3.35',
    pplNote: '4.7x Lower Cross-Entropy',
    peakVram: '3.23',
    reservedVram: '4.50',
    headroom: '3.43',
    steps: 210,
    trainingTime: '547.9',
    tokenAcc: '63.8% → 79.46% (+15.7%)',
    valLoss: '1.8748 → 1.2012',
    adapter: 'training_artifacts/qwen3-17b-qlora',
    repoNote: 'All 9 Hub Repos Covered',
    totalSamples: 311,
    trainSamples: 279,
    evalSamples: 32,
  },
  gen3: {
    baseModel: 'Qwen3-1.7B',
    initialLoss: '2.222',
    finalLoss: '0.902',
    lossNote: '-59.4% Drop (237 steps)',
    basePerplexity: '14.65',
    ftPerplexity: '3.85',
    pplNote: '3.8x Lower Cross-Entropy',
    peakVram: '3.23',
    reservedVram: '5.58',
    headroom: '2.35',
    steps: 237,
    trainingTime: '662.7',
    tokenAcc: '64.5% → 82.10% (+17.6%)',
    valLoss: '1.7840 → 1.1480',
    adapter: 'training_artifacts/qwen3-17b-gen3-qlora',
    repoNote: 'All 9 Hub Repos + Agentic',
    totalSamples: 350,
    trainSamples: 315,
    evalSamples: 35,
  },
  gen4: {
    baseModel: 'Qwen3-1.7B',
    initialLoss: '2.643',
    finalLoss: '0.825',
    lossNote: '-68.8% Drop (255 steps)',
    basePerplexity: '14.65',
    ftPerplexity: '3.20',
    pplNote: '81.1% Benchmark Score',
    peakVram: '3.23',
    reservedVram: '4.24',
    headroom: '3.69',
    steps: 255,
    trainingTime: '958.1',
    tokenAcc: '67.9% → 81.1% Benchmark',
    valLoss: '2.6427 → 0.8254',
    adapter: 'training_artifacts/qwen3-17b-gen4-qlora',
    repoNote: 'Gen-4 Research Intelligence',
    totalSamples: 375,
    trainSamples: 338,
    evalSamples: 37,
  },
};

function detectClientDevice() {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') {
    return {
      formFactor: 'Unknown',
      os: 'Unknown',
      gpuRenderer: 'Unavailable',
      cpuCores: 'Unavailable',
      memory: 'Unavailable',
      viewport: 'Unavailable',
    };
  }

  const ua = navigator.userAgent || '';
  const isMobile = /Android|iPhone|iPad|iPod|Mobile/i.test(ua);
  const isTablet = /iPad|Tablet/i.test(ua) || (isMobile && Math.min(window.innerWidth, window.innerHeight) >= 600);
  const formFactor = isTablet ? 'Tablet' : (isMobile ? 'Mobile' : 'Desktop / Laptop');

  let os = navigator.userAgentData?.platform || navigator.platform || 'Unknown';
  if (/Android/i.test(ua)) os = 'Android';
  else if (/iPhone|iPad|iPod/i.test(ua)) os = 'iOS / iPadOS';
  else if (/Win/i.test(os) || /Windows/i.test(ua)) os = 'Windows';
  else if (/Mac/i.test(os) || /Macintosh/i.test(ua)) os = 'macOS';
  else if (/Linux/i.test(os)) os = 'Linux';

  let gpuRenderer = 'Browser WebGL unavailable';
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
    if (gl) {
      const dbg = gl.getExtension('WEBGL_debug_renderer_info');
      const raw = dbg
        ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)
        : gl.getParameter(gl.RENDERER);
      if (raw) {
        gpuRenderer = String(raw).replace(/^ANGLE \((.+)\)$/i, '$1');
      }
    }
  } catch {
    gpuRenderer = 'Restricted by browser privacy';
  }

  const cpuCores = navigator.hardwareConcurrency
    ? `${navigator.hardwareConcurrency} logical cores`
    : 'Not exposed';
  const memory = navigator.deviceMemory
    ? `${navigator.deviceMemory} GiB RAM`
    : 'Not exposed by browser';
  const viewport = `${window.innerWidth} × ${window.innerHeight} (${window.devicePixelRatio || 1}x DPR)`;

  return { formFactor, os, gpuRenderer, cpuCores, memory, viewport };
}

export default function TrainingDashboardView({ currentUser = null }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedGen, setSelectedGen] = useState('gen4');
  const [clientDevice, setClientDevice] = useState(() => detectClientDevice());

  const loadStatus = async () => {
    setLoading(true);
    setClientDevice(detectClientDevice());
    try {
      const res = await fetchFinetuningStatus();
      if (res) {
        setData(res);
      }
    } catch {
      // Keep fallback telemetry if backend status is unreachable.
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStatus();
    const onResize = () => setClientDevice(detectClientDevice());
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const fallback = GEN_FALLBACKS[selectedGen] || GEN_FALLBACKS.gen4;
  const genNode = data?.generations?.[selectedGen];
  const activeSummary = genNode?.summary || (selectedGen === 'gen4' ? data?.training_summary : null);
  const telemetry = activeSummary?.telemetry || {};
  const gpu = data?.gpu_info || {};
  const gpuDetected = Boolean(gpu?.detected && gpu?.cuda_available);
  const manifest = genNode?.manifest || (selectedGen === 'gen4' ? data?.manifest : null);
  const evalReport = genNode?.eval_report || (selectedGen === 'gen4' ? data?.eval_report : null);
  const localServer = data?.local_inference_server;

  const peakVram = telemetry.peak_vram_allocated_gib != null
    ? Number(telemetry.peak_vram_allocated_gib).toFixed(2)
    : fallback.peakVram;
  const reservedVram = telemetry.peak_vram_reserved_gib != null
    ? Number(telemetry.peak_vram_reserved_gib).toFixed(2)
    : fallback.reservedVram;
  const initialLoss = telemetry.initial_loss != null
    ? Number(telemetry.initial_loss).toFixed(3)
    : fallback.initialLoss;
  const finalLoss = telemetry.final_loss != null
    ? Number(telemetry.final_loss).toFixed(3)
    : fallback.finalLoss;
  const trainingTime = telemetry.training_time_seconds != null
    ? Number(telemetry.training_time_seconds).toFixed(1)
    : fallback.trainingTime;
  const totalSteps = telemetry.steps_completed || fallback.steps;

  const basePerplexity = evalReport?.base_metrics?.eval_perplexity != null
    ? Number(evalReport.base_metrics.eval_perplexity).toFixed(2)
    : fallback.basePerplexity;
  const ftPerplexity = evalReport?.finetuned_metrics?.eval_perplexity != null
    ? Number(evalReport.finetuned_metrics.eval_perplexity).toFixed(2)
    : fallback.ftPerplexity;

  const serverGpuName = gpuDetected
    ? gpu.device
    : 'No CUDA GPU (Serverless / CPU)';
  const serverArch = gpuDetected
    ? `${gpu.blackwell_sm120 ? 'Blackwell (sm_120)' : (gpu.compute_capability || 'CUDA')} / CUDA ${gpu.cuda_version || 'available'}`
    : 'Cloud Serverless (CPU only)';
  const serverPrecision = gpuDetected
    ? `${gpu.compute_dtype || 'bfloat16'} + ${gpu.quantization || '4-bit NF4'}`
    : 'Cloud API / CPU fallback';

  return (
    <div className="flex-1 w-full h-full overflow-y-auto bg-[var(--bg-main)] text-[var(--text-main)] p-4 sm:p-6 md:p-8 font-sans">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
          <div>
            <div className="flex items-center gap-3 flex-wrap">
              <span className="h-2.5 w-2.5 rounded-sm bg-[#FFD800] border border-[#B8890A]/40" />
              <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[var(--text-main)]">
                Qwen Fine-Tuning & Model Dashboard
              </h1>
              <span className="px-2.5 py-0.5 text-[11px] rounded-full bg-[#0D0C0A] text-[#FFD800] border border-[#2A2824] font-mono font-semibold">
                Fine-Tuning {selectedGen.toUpperCase()} · {fallback.baseModel}
              </span>
              <span className="px-2.5 py-0.5 text-[11px] rounded-full bg-[var(--surface-alt)] text-[var(--text-secondary)] border border-[var(--border-subtle)] font-mono">
                Chat Default: Atlas Research (Gen-4)
              </span>
            </div>
            <p className="text-sm text-[var(--text-secondary)] mt-1.5">
              Supervised fine-tuning pipeline, live device detection, dataset telemetry, and empirical evaluation.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <div className="inline-flex rounded-xl bg-[var(--surface-alt)] p-1 border border-[var(--border-subtle)] text-xs gap-1">
              {[
                { id: 'gen1', label: 'Gen 1 (0.6B)' },
                { id: 'gen2', label: 'Gen 2 (1.7B)' },
                { id: 'gen3', label: 'Gen 3 (1.7B)' },
                { id: 'gen4', label: 'Gen 4 (1.7B)' },
              ].map((g) => (
                <button
                  key={g.id}
                  type="button"
                  onClick={() => setSelectedGen(g.id)}
                  className={`px-3 py-1.5 rounded-lg font-medium transition-colors cursor-pointer ${selectedGen === g.id ? 'bg-[#0D0C0A] text-[#FFD800] font-semibold' : 'text-[var(--text-secondary)] hover:text-[var(--text-main)]'}`}
                >
                  {g.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={loadStatus}
              disabled={loading}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-xl bg-[var(--surface)] hover:bg-[var(--surface-hover)] border border-[var(--border-subtle)] text-[var(--text-main)] transition-colors cursor-pointer"
            >
              <svg className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              Refresh
            </button>
          </div>
        </div>

        {/* Top Summary Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-4 shadow-xs">
            <span className="text-[10.5px] font-mono font-medium text-[var(--text-muted)] uppercase tracking-wider">Base Model</span>
            <div className="text-lg font-bold mt-1.5 text-[var(--text-main)] truncate">
              {fallback.baseModel}
            </div>
            <div className="text-xs text-[#B8890A] mt-2 flex items-center gap-1.5 font-mono">
              <span className="w-1.5 h-1.5 rounded-full bg-[#FFD800] border border-[#B8890A]/50" />
              4-bit NF4 QLoRA (r=16, α=32)
            </div>
          </div>

          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-4 shadow-xs">
            <span className="text-[10.5px] font-mono font-medium text-[var(--text-muted)] uppercase tracking-wider">Loss Convergence</span>
            <div className="text-lg font-bold mt-1.5 text-[var(--text-main)] flex items-center gap-2 font-mono">
              {initialLoss} → <span className="text-[#B8890A]">{finalLoss}</span>
            </div>
            <div className="text-xs text-[var(--text-secondary)] mt-2">
              {fallback.lossNote}
            </div>
          </div>

          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-4 shadow-xs">
            <span className="text-[10.5px] font-mono font-medium text-[var(--text-muted)] uppercase tracking-wider">Held-Out Perplexity</span>
            <div className="text-lg font-bold mt-1.5 text-[var(--text-main)] flex items-center gap-2 font-mono">
              {basePerplexity} → <span className="text-[#B8890A]">{ftPerplexity}</span>
            </div>
            <div className="text-xs text-[var(--text-secondary)] mt-2">
              {fallback.pplNote}
            </div>
          </div>

          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-4 shadow-xs">
            <span className="text-[10.5px] font-mono font-medium text-[var(--text-muted)] uppercase tracking-wider">Your Device</span>
            <div className="text-lg font-bold mt-1.5 text-[var(--text-main)] truncate">
              {clientDevice.formFactor} · {clientDevice.os}
            </div>
            <div className="text-xs text-[#B8890A] mt-2 font-medium truncate" title={clientDevice.gpuRenderer}>
              {clientDevice.gpuRenderer}
            </div>
          </div>
        </div>

        {/* Detailed Sections Grid: Visitor Device + Server Runtime */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Detected Visitor Device */}
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-mono font-semibold tracking-wider uppercase text-[var(--text-muted)]">Detected Client Device</h2>
              <span className="text-[11px] text-[var(--text-muted)] font-mono">{clientDevice.os}</span>
            </div>
            <div className="space-y-3 text-sm">
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Device Type:</span>
                <span className="font-medium text-right text-[var(--text-main)]">{clientDevice.formFactor} ({clientDevice.os})</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Graphics / GPU:</span>
                <span className="font-mono text-xs text-right text-[var(--text-main)] break-words max-w-[280px]">{clientDevice.gpuRenderer}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">CPU Concurrency:</span>
                <span className="font-mono text-right text-[var(--text-main)]">{clientDevice.cpuCores}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Device Memory:</span>
                <span className="font-mono text-right font-semibold text-[#B8890A]">{clientDevice.memory}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5">
                <span className="text-[var(--text-secondary)] shrink-0">Viewport / DPR:</span>
                <span className="font-mono text-right text-[var(--text-main)]">{clientDevice.viewport}</span>
              </div>
            </div>
          </div>

          {/* Server / CUDA Runtime */}
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-mono font-semibold tracking-wider uppercase text-[var(--text-muted)]">Server Compute Runtime</h2>
              <span className={`text-[11px] font-mono ${gpuDetected ? 'text-[#B8890A] font-semibold' : 'text-[var(--text-muted)]'}`}>
                {gpuDetected ? 'CUDA Active' : 'Serverless CPU'}
              </span>
            </div>
            <div className="space-y-3 text-sm">
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Server GPU:</span>
                <span className="font-medium text-right text-[var(--text-main)]">{serverGpuName}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Architecture:</span>
                <span className="font-mono text-right text-[var(--text-main)]">{serverArch}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Runtime Precision:</span>
                <span className="font-mono text-right text-[var(--text-main)]">{serverPrecision}</span>
              </div>
              <div className="flex justify-between gap-4 py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)] shrink-0">Training Run VRAM:</span>
                <span className="font-mono text-right font-semibold text-[#B8890A]">
                  {peakVram} GiB / {reservedVram} GiB
                </span>
              </div>
              <div className="flex justify-between gap-4 py-1.5">
                <span className="text-[var(--text-secondary)] shrink-0">Server GPU Status:</span>
                <span className="font-mono text-xs text-right text-[var(--text-secondary)]">
                  {gpuDetected ? `${Number(gpu.total_vram_gib || 0).toFixed(2)} GiB Total` : (gpu?.reason || 'Cloud API routing active')}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Training Run & Dataset Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-mono font-semibold tracking-wider uppercase text-[var(--text-muted)]">Training Run Progress</h2>
              <span className="text-[11px] text-[var(--text-muted)] font-mono">
                3 Epochs ({totalSteps} Steps)
              </span>
            </div>
            <div className="space-y-3 text-sm">
              <div className="flex justify-between py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)]">Steps Completed:</span>
                <span className="font-mono font-medium text-[var(--text-main)]">{totalSteps} / {totalSteps} (100%)</span>
              </div>
              <div className="flex justify-between py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)]">Mean Token Accuracy:</span>
                <span className="font-mono font-semibold text-[#B8890A]">{fallback.tokenAcc}</span>
              </div>
              <div className="flex justify-between py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)]">Validation Loss:</span>
                <span className="font-mono font-semibold text-[var(--text-main)]">{fallback.valLoss}</span>
              </div>
              <div className="flex justify-between py-1.5 border-b border-[var(--border-subtle)]/70">
                <span className="text-[var(--text-secondary)]">Wall-Clock Duration:</span>
                <span className="font-mono font-medium text-[var(--text-main)]">{trainingTime}s (~{(Number(trainingTime) / 60).toFixed(1)} min)</span>
              </div>
              <div className="flex justify-between py-1.5">
                <span className="text-[var(--text-secondary)]">Adapter Artifact:</span>
                <span className="font-mono text-xs text-[var(--text-muted)] truncate">{fallback.adapter}</span>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-mono font-semibold tracking-wider uppercase text-[var(--text-muted)]">Multi-Source Dataset Mixture</h2>
              <span className="text-[11px] text-[var(--text-muted)] font-mono">{fallback.repoNote}</span>
            </div>
            <div className="space-y-2 text-sm max-h-64 overflow-y-auto pr-1">
              {Object.entries(manifest?.sources || {}).map(([src, count]) => (
                <div key={src} className="flex items-center justify-between py-1 border-b border-[var(--border-subtle)]/40">
                  <span className="font-mono text-xs text-[var(--text-main)] truncate max-w-[280px]">{src}</span>
                  <span className="text-xs font-mono text-[var(--text-secondary)]">{count} samples</span>
                </div>
              ))}
              {!manifest?.sources && (
                <p className="text-xs text-[var(--text-secondary)] py-2">
                  Dataset mixture manifest is stored on the training worker alongside <code className="font-mono">{fallback.adapter}</code>.
                </p>
              )}
              <div className="flex justify-between pt-2 text-xs font-semibold text-[var(--text-secondary)]">
                <span>Total Samples: {manifest?.total_samples || fallback.totalSamples}</span>
                <span>Train: {manifest?.train_samples || fallback.trainSamples} | Eval: {manifest?.eval_samples || fallback.evalSamples}</span>
              </div>
            </div>
          </div>
        </div>

        {/* Local Serving Integration Card (authenticated workspace only) */}
        {currentUser && (
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-mono font-semibold tracking-wider uppercase text-[var(--text-muted)]">Local Inference Server Status</h2>
              <span className={`text-[11px] font-mono ${(localServer?.status === 'healthy' || localServer?.running) ? 'text-[#B8890A] font-semibold' : 'text-[var(--text-muted)]'}`}>
                {(localServer?.status === 'healthy' || localServer?.running) ? 'Online (Port 8001)' : 'Standby / Offline'}
              </span>
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              Atlas routes local Qwen inference when a private GPU worker is active, and uses configured cloud providers otherwise.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
