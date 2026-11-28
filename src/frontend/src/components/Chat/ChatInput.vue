<template>
  <div class="input-area-wrapper">
    <div v-if="chatStore.currentPendingHitl" class="hitl-panel">
      <div class="hitl-panel-header">
        <span class="hitl-icon"><i class="fa-solid fa-circle-question" aria-hidden="true"></i></span>
        <span>
          <strong>{{ language === 'ar' ? 'نحتاج تفصيلة صغيرة منك' : 'Just need a bit more from you' }}</strong>
          <small>{{ language === 'ar' ? 'سيكمل Chalkmind البحث حسب اختيارك' : 'Chalkmind will continue the original search based on your choice' }}</small>
        </span>
      </div>

      <div class="hitl-panel-prompt">{{ chatStore.currentPendingHitl.prompt }}</div>

      <div
        v-if="chatStore.currentPendingHitl.options && chatStore.currentPendingHitl.options.length"
        class="hitl-options"
      >
        <button
          v-for="option in chatStore.currentPendingHitl.options"
          :key="option"
          type="button"
          class="hitl-option"
          @click="selectHitlOption(option)"
        >
          {{ option }}
        </button>
      </div>
    </div>

    <div :class="['input-area', { 'hitl-active': chatStore.currentPendingHitl, 'is-recording': isRecording, 'is-paused': isPaused, 'has-text': hasText }]">
      <template v-if="!isRecording">
        <textarea data-gramm="false" data-gramm_editor="false" spellcheck="false"
          ref="textareaRef"
          v-model="chatStore.userInput"
          class="chat-input-textarea" :placeholder="isTranscribing ? copy.transcribing : copy.placeholder"
          :disabled="chatStore.isInputLocked || isTranscribing"
          rows="1"
          @keydown="handleKeyDown"
          @compositionstart="handleCompositionStart"
          @compositionend="handleCompositionEnd"
          @input="autoResize"
        ></textarea>

        <div class="composer-bar">
          <button class="voice-btn" type="button" :title="copy.record" :aria-label="copy.record" @click="toggleRecording">
            <i class="fa-solid fa-microphone" aria-hidden="true"></i>
            <span class="voice-btn__label">{{ copy.voice }}</span>
          </button>

          <span class="composer-hint" aria-hidden="true">{{ isTranscribing ? copy.transcribing : copy.hint }}</span>

          <button
            v-if="chatStore.isViewingStreamingSession"
            type="button"
            class="send-btn stop-btn"
            :title="copy.stop"
            :aria-label="copy.stop"
            @click="chatStore.handleStop"
          >
            <i class="fa-solid fa-stop" aria-hidden="true"></i>
          </button>

          <button
            v-else
            type="button"
            class="send-btn"
            :disabled="chatStore.isLoading || isTranscribing || !hasText"
            :title="chatStore.isLoading ? copy.busy : isTranscribing ? copy.transcribing : copy.send"
            :aria-label="copy.send"
            @click="onSend"
          >
            <i :class="isTranscribing ? 'fa-solid fa-spinner fa-spin' : 'fa-solid fa-arrow-up'" aria-hidden="true"></i>
          </button>
        </div>
      </template>

      <div v-else class="voice-recording" @pointermove="trackGesture" @pointerup="finishGesture">
        <button type="button" class="voice-cancel" :aria-label="copy.cancelRecording" :title="copy.cancelRecording" @click="cancelRecording">
          <i class="fa-regular fa-trash-can" aria-hidden="true"></i>
        </button>

        <span :class="['rec-indicator', { paused: isPaused }]" aria-hidden="true"><span class="rec-dot"></span></span>
        <strong class="rec-time">{{ recordingTime }}</strong>

        <div :class="['rec-wave', { paused: isPaused }]" aria-hidden="true">
          <span v-for="(level, index) in waveLevels" :key="index" :style="{ '--level': level }"></span>
        </div>

        <span class="voice-hint" role="status">{{ recordingLimitReached ? copy.limitReached : isPaused ? copy.paused : copy.recording }}</span>

        <button
          v-if="!recordingLimitReached"
          type="button"
          class="voice-pause"
          :aria-label="isPaused ? copy.resume : copy.pause"
          :title="isPaused ? copy.resume : copy.pause"
          @click="toggleRecordingPause"
        >
          <i :class="isPaused ? 'fa-solid fa-play' : 'fa-solid fa-pause'" aria-hidden="true"></i>
        </button>
        <button type="button" class="voice-send" :aria-label="copy.finish" :title="copy.finish" @click="stopRecording(false, true)">
          <i class="fa-solid fa-arrow-up" aria-hidden="true"></i>
        </button>
      </div>
    </div>
    <p class="input-footnote">{{ copy.footnote }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue';
import { useChatStore } from '@/stores/chat';

const props = defineProps<{ language: 'en' | 'ar' }>();
const chatStore = useChatStore();
const textareaRef = ref<HTMLTextAreaElement | null>(null);
const isComposing = ref(false);
const recorder = ref<MediaRecorder | null>(null);
const audioChunks = ref<Blob[]>([]);
const isRecording = ref(false);
const isTranscribing = ref(false);
const startedAt = ref(0);
const elapsed = ref(0);
const isPaused = ref(false);
const recordingLimitReached = ref(false);
const locked = ref(false);
const startPoint = ref<{ x: number; y: number } | null>(null);
let timer: number | undefined;
const recordingTime = computed(() => `0:${String(elapsed.value).padStart(2, '0')}`);
const hasText = computed(() => chatStore.userInput.trim().length > 0);

/**
 * The live level meter shown while recording: a rolling strip of bars, newest on
 * the right, each the loudness of a short slice of what the microphone hears.
 * It reads the same stream the recorder records; nothing extra is captured.
 */
const WAVE_BARS = 34;
const WAVE_FLOOR = 0.08;
const waveLevels = ref<number[]>(Array(WAVE_BARS).fill(WAVE_FLOOR));
let meterContext: AudioContext | null = null;
let meterFrame = 0;
let meterLast = 0;

const stopMeter = () => {
  cancelAnimationFrame(meterFrame);
  meterFrame = 0;
  meterContext?.close().catch(() => undefined);
  meterContext = null;
  waveLevels.value = Array(WAVE_BARS).fill(WAVE_FLOOR);
};

const startMeter = (stream: MediaStream) => {
  stopMeter();
  const AudioContextClass = window.AudioContext
    || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextClass) return;
  try {
    meterContext = new AudioContextClass();
    const analyser = meterContext.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.5;
    meterContext.createMediaStreamSource(stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    const tick = (now: number) => {
      meterFrame = requestAnimationFrame(tick);
      if (now - meterLast < 70 || isPaused.value) return;
      meterLast = now;
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (let i = 0; i < samples.length; i += 1) {
        const v = (samples[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / samples.length);
      const level = Math.min(1, Math.max(WAVE_FLOOR, Math.pow(rms * 4.2, 0.8)));
      waveLevels.value = [...waveLevels.value.slice(1), level];
    };
    meterFrame = requestAnimationFrame(tick);
  } catch {
    stopMeter();
  }
};

const copy = computed(() => props.language === 'ar'
  ? {
      transcribing: 'جارٍ تحويل رسالتك الصوتية إلى نص…',
      placeholder: 'اسأل عن الدرجات أو الحضور…',
      voice: 'صوت',
      record: 'تسجيل رسالة صوتية',
      hint: 'Enter للإرسال · Shift + Enter لسطر جديد',
      stop: 'إيقاف الإجابة',
      send: 'إرسال',
      busy: 'يتم إنشاء إجابة الآن',
      pause: 'إيقاف التسجيل مؤقتًا',
      resume: 'استئناف التسجيل',
      finish: 'إنهاء وإرسال التسجيل',
      footnote: 'قد يخطئ Chalkmind أحيانًا. تحقّق من الأمور المهمة مع المدرسة.',
      cancelRecording: 'حذف التسجيل',
      limitReached: 'وصلت إلى دقيقة — أرسل أو احذف',
      paused: 'التسجيل متوقف مؤقتًا',
      recording: 'جارٍ التسجيل',
      nothingHeard: 'لم أسمع شيئًا في التسجيل. حاول مرة أخرى أو اكتب سؤالك.',
      noTranscript: 'لا يمكن تحويل الرسائل الصوتية إلى نص الآن. من فضلك اكتب سؤالك.',
      uploadFailed: 'تعذّر إرسال الرسالة الصوتية. حاول مرة أخرى أو اكتب سؤالك.',
    }
  : {
      transcribing: 'Turning your voice note into text…',
      placeholder: 'Ask about grades or attendance…',
      voice: 'Voice',
      record: 'Record a voice message',
      hint: 'Enter to send · Shift + Enter for a new line',
      stop: 'Stop the answer',
      send: 'Send',
      busy: 'An answer is being written',
      pause: 'Pause recording',
      resume: 'Resume recording',
      finish: 'Finish and send recording',
      footnote: 'Chalkmind can make mistakes. Check important details with the school.',
      cancelRecording: 'Delete recording',
      limitReached: '1 minute reached — send or delete',
      paused: 'Recording paused',
      recording: 'Listening…',
      nothingHeard: "I couldn't hear anything in that recording. Try again, or type your question.",
      noTranscript: "Voice notes can't be transcribed right now. Please type your question.",
      uploadFailed: "Your voice note couldn't be sent. Try again, or type your question.",
    });

/**
 * What the browser records with, and how much of it.
 *
 * Opus in WebM is what Chrome and Firefox record; Safari records AAC in MP4. Asking for
 * a container the browser lacks throws, so the first supported one is used and the
 * browser's default stands where none is. 32 kbit/s is plenty for speech and keeps a
 * minute's note under 300 KB — what is stored, uploaded and played back.
 */
const recorderOptions = (): MediaRecorderOptions => {
  const supported = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
    .find((type) => typeof MediaRecorder.isTypeSupported === 'function' && MediaRecorder.isTypeSupported(type));
  return { ...(supported ? { mimeType: supported } : {}), audioBitsPerSecond: 32_000 };
};

/**
 * Send the recording to the server, and put its words in the composer.
 *
 * The transcript is the message. A note whose transcript came back is queued with it
 * and the text appears where the parent can read — and correct — it before sending; a
 * note nobody could transcribe is not sent as a message at all, because the assistant
 * would be answering silence. The recording is already stored on the server either way.
 */
const attachRecording = async (blob: Blob, durationSeconds: number, sendImmediately: boolean) => {
  isTranscribing.value = true;
  try {
    const attachment = await chatStore.attachVoiceNote(blob, durationSeconds);
    if (attachment.transcript_status === 'ok' && attachment.transcript) {
      chatStore.userInput = [chatStore.userInput.trim(), attachment.transcript.trim()].filter(Boolean).join(' ');
      if (sendImmediately) await onSend();
      return;
    }
    alert(attachment.transcript_status === 'empty' ? copy.value.nothingHeard : copy.value.noTranscript);
  } catch {
    alert(copy.value.uploadFailed);
  } finally {
    isTranscribing.value = false;
  }
};

const stopRecording = (discard = false, sendImmediately = false) => {
  stopMeter();
  window.clearInterval(timer); isRecording.value = false; isPaused.value = false; recordingLimitReached.value = false;
  const active = recorder.value;
  if (!active || active.state === 'inactive') return;
  active.ondataavailable = (event) => { if (!discard && event.data.size) audioChunks.value.push(event.data); };
  active.onstop = async () => {
    active.stream.getTracks().forEach((track) => track.stop());
    const chunks = audioChunks.value;
    audioChunks.value = [];
    recorder.value = null;
    if (!discard && chunks.length) {
      await attachRecording(new Blob(chunks, { type: active.mimeType || 'audio/webm' }), elapsed.value, sendImmediately);
    }
  };
  active.stop();
};
const toggleRecording = async (event: MouseEvent) => {
  if (isRecording.value) return stopRecording();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recorder.value = new MediaRecorder(stream, recorderOptions()); audioChunks.value = []; elapsed.value = 0; isPaused.value = false; recordingLimitReached.value = false; startedAt.value = Date.now(); startPoint.value = { x: event.clientX, y: event.clientY }; locked.value = false; isRecording.value = true; recorder.value.start();
    startMeter(stream);
    timer = window.setInterval(() => {
      if (!isPaused.value) elapsed.value = Math.min(60, elapsed.value + 1);
      if (elapsed.value >= 60) {
        const active = recorder.value;
        if (active?.state === 'recording') active.pause();
        isPaused.value = true;
        recordingLimitReached.value = true;
        window.clearInterval(timer);
      }
    }, 1000);
  } catch { alert('Please allow microphone access to record a voice message.'); }
};
const toggleRecordingPause = () => {
  const active = recorder.value;
  if (!active || recordingLimitReached.value) return;
  if (active.state === 'recording') { active.pause(); isPaused.value = true; }
  else if (active.state === 'paused') { active.resume(); isPaused.value = false; }
};
const trackGesture = (event: PointerEvent) => { if (!startPoint.value || locked.value) return; if (startPoint.value.y - event.clientY > 60) locked.value = true; };
const finishGesture = (event: PointerEvent) => { if (!startPoint.value || locked.value) return; if (startPoint.value.x - event.clientX > 100) cancelRecording(); };
const cancelRecording = () => stopRecording(true);
onBeforeUnmount(() => stopRecording(true));

const handleCompositionStart = () => { isComposing.value = true; };
const handleCompositionEnd = () => { isComposing.value = false; };

const handleKeyDown = (event: KeyboardEvent) => {
  if (event.key === 'Enter' && !event.shiftKey && !isComposing.value) {
    event.preventDefault();
    onSend();
  }
};

const autoResize = () => {
  if (!textareaRef.value) return;
  textareaRef.value.style.height = 'auto';
  textareaRef.value.style.height = Math.min(textareaRef.value.scrollHeight, 140) + 'px';
};

const resetTextareaHeight = () => {
  if (textareaRef.value) textareaRef.value.style.height = 'auto';
};

const focusTextarea = async () => {
  await nextTick();
  textareaRef.value?.focus({ preventScroll: true });
  autoResize();
};

const selectHitlOption = async (option: string) => {
  chatStore.selectHitlOption(option);
  await focusTextarea();
};

const onSend = async () => {
  const text = chatStore.userInput.trim();
  if (!text || chatStore.isLoading || isComposing.value || isTranscribing.value) return;
  await chatStore.handleSend();
  await nextTick();
  resetTextareaHeight();
};
</script>
