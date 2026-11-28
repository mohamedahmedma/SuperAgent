<template>
  <div class="wa-login" :dir="language === 'ar' ? 'rtl' : 'ltr'" :lang="language">
    <template v-if="wa.status === 'idle'">
      <p class="wa-lead">
        {{
          language === 'ar'
            ? 'أنشئ أو فعّل حساب ولي الأمر باستخدام رقم واتساب المسجّل لدى المدرسة.'
            : 'Create or activate your parent account with the WhatsApp number registered at school.'
        }}
      </p>

      <button class="wa-primary" type="button" :disabled="wa.busy" @click="start">
        <i :class="wa.busy ? 'fa-solid fa-spinner fa-spin' : 'fa-brands fa-whatsapp'"></i>
        <span>
          {{
            wa.busy
              ? language === 'ar'
                ? 'جارٍ التحضير…'
                : 'Preparing…'
              : language === 'ar'
                ? 'إنشاء الحساب عبر واتساب'
                : 'Register with WhatsApp'
          }}
        </span>
      </button>
    </template>

    <template v-else-if="wa.status === 'waiting'">
      <ol class="wa-steps">
        <li>
          {{
            language === 'ar'
              ? 'اضغط الزر بالأسفل — سيفتح واتساب برسالة جاهزة.'
              : 'Tap the button below — WhatsApp will open with a prepared message.'
          }}
        </li>
        <li>
          <strong>
            {{
              language === 'ar'
                ? 'اضغط زر الإرسال داخل واتساب'
                : 'Tap Send inside WhatsApp'
            }}
          </strong>
          {{
            language === 'ar'
              ? ' — لن تُرسل الرسالة تلقائيًا.'
              : ' — the message is not sent automatically.'
          }}
        </li>
        <li>
          {{
            language === 'ar'
              ? 'سنرد عليك برمز من ٦ أرقام، اكتبه هنا.'
              : 'We will reply with a 6-digit code. Enter it here.'
          }}
        </li>
      </ol>

      <a class="wa-primary" :href="wa.link" target="_blank" rel="noopener noreferrer">
        <i class="fa-brands fa-whatsapp"></i>
        <span>{{ language === 'ar' ? 'افتح واتساب وأرسل الرسالة' : 'Open WhatsApp and send the message' }}</span>
      </a>

      <p class="wa-waiting">
        <i class="fa-solid fa-spinner fa-spin"></i>
        {{ language === 'ar' ? 'في انتظار رسالتك…' : 'Waiting for your message…' }}
      </p>

      <details class="wa-fallback">
        <summary>{{ language === 'ar' ? 'لم يفتح واتساب؟' : 'WhatsApp did not open?' }}</summary>
        <p>{{ language === 'ar' ? 'أرسل هذه الرسالة يدويًا إلى الرقم:' : 'Send this message manually to:' }}</p>
        <p class="wa-copyable">{{ wa.businessNumber }}</p>
        <p class="wa-copyable">{{ wa.message }}</p>
      </details>

      <button class="wa-secondary" type="button" @click="cancel">
        {{ language === 'ar' ? 'إلغاء' : 'Cancel' }}
      </button>
    </template>

    <template v-else-if="wa.status === 'code_sent'">
      <p class="wa-lead">
        <template v-if="wa.displayName">
          {{ language === 'ar' ? `أهلًا ${wa.displayName} —` : `Welcome ${wa.displayName} —` }}
        </template>
        {{
          language === 'ar'
            ? ' أرسلنا رمزًا من ٦ أرقام إلى واتساب.'
            : ' We sent a 6-digit code to WhatsApp.'
        }}
      </p>

      <form class="wa-code-form" @submit.prevent="submit">
        <label class="form-field">
          <span>{{ language === 'ar' ? 'رمز التحقق' : 'Verification code' }}</span>
          <span class="field-input">
            <i class="fa-solid fa-key"></i>
            <input
              class="wa-otp-input"
              ref="codeInput"
              v-model="wa.code"
              type="text"
              inputmode="numeric"
              autocomplete="one-time-code"
              maxlength="6"
              placeholder="••••••"
              dir="ltr"
              @focus="onOtpFocus"
              @blur="onOtpBlur"
            />
          </span>
        </label>

        <p v-if="wa.error" class="wa-error" role="alert">{{ errorText }}</p>

        <button class="wa-primary" type="submit" :disabled="wa.busy || wa.code.trim().length < 6">
          <i :class="wa.busy ? 'fa-solid fa-spinner fa-spin' : language === 'ar' ? 'fa-solid fa-arrow-left' : 'fa-solid fa-arrow-right'"></i>
          <span>
            {{
              wa.busy
                ? language === 'ar'
                  ? 'جارٍ التحقق…'
                  : 'Verifying…'
                : language === 'ar'
                  ? 'تأكيد'
                  : 'Verify'
            }}
          </span>
        </button>
      </form>

      <button class="wa-secondary" type="button" @click="cancel">
        {{ language === 'ar' ? 'البدء من جديد' : 'Start over' }}
      </button>
    </template>

    <template v-else>
      <p class="wa-error" role="alert">{{ errorText }}</p>
      <button class="wa-primary" type="button" @click="start">
        <i class="fa-solid fa-rotate-right"></i>
        <span>{{ language === 'ar' ? 'المحاولة مرة أخرى' : 'Try again' }}</span>
      </button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';

const props = defineProps<{
  language: 'ar' | 'en';
  flow?: 'register';
}>();

const authStore = useAuthStore();
const wa = computed(() => authStore.whatsapp);
const codeInput = ref<HTMLInputElement | null>(null);


// aurexis-otp-privacy-v10-4-2
// OTP is treated as a private secret.
// While the OTP field is active, the robot deliberately looks away.
const notifyRobotOtpPrivacy = (mode: 'idle' | 'away') => {
  window.dispatchEvent(
    new CustomEvent('aurexis-password-privacy', {
      detail: { mode },
    })
  );
};

const onOtpFocus = () => {
  notifyRobotOtpPrivacy('away');
};

const onOtpBlur = () => {
  notifyRobotOtpPrivacy('idle');
};
const MESSAGES_AR: Record<string, string> = {
  bad_code: 'الرمز غير صحيح. تحقّق من الرسالة وحاول مرة أخرى.',
  too_many_attempts: 'محاولات كثيرة غير صحيحة. ابدأ من جديد للحصول على رمز جديد.',
  expired: 'انتهت صلاحية الطلب. ابدأ من جديد.',
  already_used: 'تم استخدام هذا الرمز بالفعل. ابدأ من جديد.',
  not_ready: 'لم نستلم رسالتك بعد. أرسل الرسالة من واتساب أولًا.',
  not_found: 'انتهت هذه الجلسة. ابدأ من جديد.',
  rejected: 'هذا الرقم غير مسجّل لدى المدرسة. تواصل مع إدارة المدرسة لإضافته.',
  not_configured: 'الدخول عبر واتساب غير متاح حاليًا. برجاء التواصل مع إدارة المدرسة.',
};

const MESSAGES_EN: Record<string, string> = {
  bad_code: 'That code is incorrect. Check the WhatsApp message and try again.',
  too_many_attempts: 'Too many incorrect attempts. Start again to request a new code.',
  expired: 'This request has expired. Please start again.',
  already_used: 'This code has already been used. Please start again.',
  not_ready: 'We have not received your message yet. Send the WhatsApp message first.',
  not_found: 'This sign-in session has ended. Please start again.',
  rejected: 'This number is not registered with the school. Contact the school administration.',
  not_configured: 'WhatsApp sign-in is currently unavailable. Please contact the school administration.',
};

const errorText = computed(() => {
  const messages = props.language === 'ar' ? MESSAGES_AR : MESSAGES_EN;
  return messages[wa.value.errorCode] || wa.value.error;
});

const start = () => authStore.startWhatsAppLogin();
const cancel = () => {
  notifyRobotOtpPrivacy('idle');
  authStore.resetWhatsApp();
};
const submit = () => authStore.submitWhatsAppCode();

watch(
  () => wa.value.status,
  async (status) => {
    if (status === 'code_sent') {
      await nextTick();
      codeInput.value?.focus();
      notifyRobotOtpPrivacy('away');
    } else {
      notifyRobotOtpPrivacy('idle');
    }
  }
);

onBeforeUnmount(() => {
  notifyRobotOtpPrivacy('idle');
  authStore.resetWhatsApp();
});
</script>

<style scoped>
.wa-login {
  display: flex;
  flex-direction: column;
  gap: 14px;
  text-align: start;
}

.wa-lead {
  margin: 0;
  color: var(--pencil);
  font-size: var(--fs-14);
  line-height: 1.65;
}

/* A real sequence the parent follows, so it is numbered. */
.wa-steps {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
  counter-reset: wa-step;
  color: var(--graphite);
  font-size: var(--fs-14);
  line-height: 1.55;
}

.wa-steps li {
  position: relative;
  padding-inline-start: 36px;
  counter-increment: wa-step;
}

.wa-steps li::before {
  content: counter(wa-step);
  position: absolute;
  top: 0;
  inset-inline-start: 0;
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border: 1px solid var(--rule-strong);
  border-radius: 50%;
  color: var(--ink);
  font-size: var(--fs-12);
  font-weight: 600;
}

.wa-steps strong {
  color: var(--ink);
  font-weight: 600;
}

.wa-primary,
.wa-secondary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  width: 100%;
  min-height: 48px;
  padding: 0 18px;
  border: 1px solid transparent;
  border-radius: var(--r-md);
  font: inherit;
  font-size: var(--fs-15);
  font-weight: 500;
  cursor: pointer;
  text-decoration: none;
  transition: background-color var(--dur-1) ease, border-color var(--dur-1) ease, transform var(--dur-1) ease;
}

.wa-primary {
  color: #fff;
  background: var(--whatsapp);
}

.wa-primary i {
  font-size: 18px;
}

.wa-primary:hover:not([disabled]) {
  background: var(--whatsapp-hover);
}

.wa-primary:active:not([disabled]) {
  transform: scale(0.99);
}

.wa-primary[disabled] {
  opacity: 0.55;
  cursor: not-allowed;
}

.wa-secondary {
  min-height: 42px;
  border-color: var(--rule-strong);
  color: var(--pencil);
  background: transparent;
  font-size: var(--fs-14);
}

.wa-secondary:hover {
  color: var(--ink);
  border-color: var(--ink);
  background: var(--wash);
}

.wa-waiting {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  color: var(--pencil);
  font-size: var(--fs-13);
}

.wa-fallback {
  padding: 10px 14px;
  border: 1px solid var(--rule);
  border-radius: var(--r-md);
  background: var(--paper-sunk);
  font-size: var(--fs-13);
}

.wa-fallback summary {
  color: var(--ink);
  font-weight: 500;
}

.wa-fallback p {
  margin: 8px 0 0;
  color: var(--pencil);
}

.wa-copyable {
  padding: 8px 10px;
  border: 1px dashed var(--rule-strong);
  border-radius: var(--r-sm);
  color: var(--graphite) !important;
  background: var(--paper-raised);
  font-family: var(--font-mono);
  font-size: var(--fs-13);
  overflow-wrap: anywhere;
  user-select: all;
  unicode-bidi: plaintext;
}

.wa-code-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form-field {
  display: grid;
  gap: 6px;
}

.form-field > span:first-child {
  color: var(--graphite);
  font-size: var(--fs-13);
  font-weight: 500;
}

.field-input {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 52px;
  padding: 0 16px;
  border: 1px solid var(--rule-strong);
  border-radius: var(--r-md);
  color: var(--faint);
  background: var(--paper-raised);
  transition: border-color var(--dur-1) ease, box-shadow var(--dur-1) ease;
}

.field-input:focus-within {
  border-color: var(--ink);
  box-shadow: var(--focus-ring);
}

.wa-otp-input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  color: var(--ink);
  background: none;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: 0.5em;
  font-variant-numeric: tabular-nums;
}

.wa-otp-input::placeholder {
  color: var(--rule-strong);
}

.wa-error {
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--r-sm);
  color: var(--bad);
  background: var(--bad-soft);
  font-size: var(--fs-13);
}
</style>
