<template>
  <section class="welcome-screen" :lang="language" :dir="language === 'ar' ? 'rtl' : 'ltr'">
    <div class="welcome-intro">
      <div class="welcome-mark" aria-hidden="true">
        <span class="welcome-mark__lens"><BrandLogo size="xl" /></span>
      </div>
      <h2>
        <span class="welcome-greeting lit">{{ greeting }}</span>
        <span class="welcome-heading">{{ copy.heading }}</span>
      </h2>
      <p class="welcome-description">{{ copy.description }}</p>
    </div>

    <section class="suggested-questions" aria-labelledby="question-starters-title">
      <h3 id="question-starters-title">{{ copy.questionsTitle }}</h3>
      <ul class="question-grid">
        <li v-for="question in questions" :key="question.text">
          <button type="button" class="question-card" @click="$emit('use-question', question.text)">
            <span class="question-icon"><i :class="question.icon" aria-hidden="true"></i></span>
            <span class="question-text">{{ question.text }}</span>
            <i :class="['question-arrow', language === 'ar' ? 'fa-solid fa-arrow-left' : 'fa-solid fa-arrow-right']" aria-hidden="true"></i>
          </button>
        </li>
      </ul>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import BrandLogo from '@/components/BrandLogo.vue';

const props = defineProps<{ language: 'en' | 'ar' }>();
defineEmits<{ (e: 'use-question', question: string): void }>();

const content = {
  en: {
    morning: 'Good morning.',
    afternoon: 'Good afternoon.',
    evening: 'Good evening.',
    heading: 'What would you like to know about school today?',
    description: 'Ask about grades, attendance, the timetable or school policies. Answers come from the school’s own records and documents.',
    questionsTitle: 'Parents often ask',
    questions: [
      { icon: 'fa-solid fa-graduation-cap', text: 'How can I check my child’s grades?' },
      { icon: 'fa-regular fa-calendar-check', text: 'How can I check my child’s attendance?' },
      { icon: 'fa-regular fa-clock', text: 'Where can I find the school timetable?' },
      { icon: 'fa-regular fa-envelope', text: 'How can I contact the school?' },
    ],
  },
  ar: {
    morning: 'صباح الخير.',
    afternoon: 'مساء الخير.',
    evening: 'مساء الخير.',
    heading: 'ماذا تريد أن تعرف عن المدرسة اليوم؟',
    description: 'اسأل عن الدرجات أو الحضور أو جدول الحصص أو سياسات المدرسة. تأتي الإجابات من سجلات المدرسة ووثائقها.',
    questionsTitle: 'يسأل أولياء الأمور كثيرًا',
    questions: [
      { icon: 'fa-solid fa-graduation-cap', text: 'كيف أتحقق من درجات طفلي؟' },
      { icon: 'fa-regular fa-calendar-check', text: 'كيف أتحقق من حضور طفلي؟' },
      { icon: 'fa-regular fa-clock', text: 'أين أجد جدول الحصص؟' },
      { icon: 'fa-regular fa-envelope', text: 'كيف أتواصل مع المدرسة؟' },
    ],
  },
} as const;

const copy = computed(() => content[props.language]);
const questions = computed(() => copy.value.questions);

const greeting = computed(() => {
  const hour = new Date().getHours();
  if (hour < 12) return copy.value.morning;
  if (hour < 18) return copy.value.afternoon;
  return copy.value.evening;
});
</script>
