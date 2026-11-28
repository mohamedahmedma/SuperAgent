<template>
  <span
    :class="['aurexis-logo-object', 'cm-mark', `aurexis-logo-object--${size}`, { 'cm-mark--on-light': onLight, 'cm-mark--on-board': onNavy }]"
    aria-hidden="true"
  >
    <!-- The Chalkmind mark: a stick of chalk whose tip opens into a small network of ideas.
         Same geometry as the school console's /brand/chalkmind-mark.svg. -->
    <svg viewBox="0 0 64 64" fill="none" focusable="false">
      <path d="M42.6 13.2 50.4 33.8" stroke="#7C8A83" stroke-width="3.2" stroke-linecap="round" />
      <path class="cm-mark__chalk" d="M33.4 29.4 42.6 13.2M33.4 29.4 50.4 33.8" :stroke="chalk" stroke-width="3" stroke-linecap="round" />
      <path class="cm-mark__chalk" d="M10.5 56.5 33.4 29.4" :stroke="chalk" stroke-width="11" stroke-linecap="round" />
      <circle class="cm-mark__node" cx="33.4" cy="29.4" r="3.6" :fill="onLight ? '#FFFFFF' : '#151D19'" :stroke="chalk" stroke-width="2" />
      <circle cx="42.6" cy="13.2" r="5.6" fill="#F5C842" />
      <circle cx="50.4" cy="33.8" r="5.6" fill="#F5C842" />
    </svg>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(
  defineProps<{ size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl'; onNavy?: boolean; onLight?: boolean }>(),
  { size: 'md', onNavy: false, onLight: false }
);

// Drawn for the dark board; on a light ground the chalk turns to ink so it keeps its shape.
const chalk = computed(() => (props.onLight ? '#151D19' : '#F2F0E9'));
</script>
