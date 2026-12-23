<!-- Adapted from Vue Bits BranchedMenu by David Haz. See web/public/assets/vue-bits-license.txt. -->
<script setup lang="ts">
import { HugeiconsIcon, type IconArray } from '@hugeicons/vue'
import { ref, watch, type CSSProperties } from 'vue'

type BranchRow = { value: string; label: string; title: string; icon?: IconArray }
type BranchGroup = BranchRow & { status?: string; children: BranchRow[] }

const props = defineProps<{
  items: BranchGroup[]
  active: string | null
  activeGroup: string | null
}>()
const emit = defineEmits<{
  select: [value: string]
  host: [value: string, element: HTMLElement | null]
}>()

const padding = 6
const rowHeight = 36
const indent = 40
const trunk = 14
const curve = 10
const endX = indent - 8
const branchY = (index: number) => padding + index * rowHeight + rowHeight / 2
const arc = (index: number) => `A ${curve} ${curve} 0 0 0 ${trunk + curve} ${branchY(index)} H ${endX}`
const branch = (index: number) => `M ${trunk} ${branchY(index) - curve} ${arc(index)}`
const reach = (index: number) => `M ${trunk} 0 V ${branchY(index) - curve} ${arc(index)}`
const length = (index: number) => branchY(index) - curve + Math.PI * curve / 2 + endX - trunk - curve

function defaultGroup() {
  return props.items.find(item => item.value === props.activeGroup && item.children.length)
    ?? props.items.find(item => item.children.length)
}

const first = defaultGroup()
const open = ref(new Set(first ? [first.value] : []))
watch(() => [props.activeGroup, props.active], ([value]) => {
  if (value && props.items.some(item => item.value === value && item.children.length)) {
    open.value = new Set([...open.value, value])
  }
})

function toggle(item: BranchGroup) {
  if (!item.children.length) {
    emit('select', item.value)
    return
  }
  const next = new Set(open.value)
  if (next.has(item.value)) next.delete(item.value)
  else next.add(item.value)
  open.value = next
}

function setHost(value: string, element: unknown) {
  emit('host', value, element instanceof HTMLElement ? element : null)
}

const layout = {
  '--bm-row': `${rowHeight}px`, '--bm-indent': `${indent}px`,
} as CSSProperties
</script>

<template>
  <div class="branched-menu" aria-label="Agent chats" role="group" :style="layout">
    <div v-for="item in items" :key="item.value" class="bm-group" :data-open="open.has(item.value)">
      <div class="bm-row bm-heading-row">
        <button
          type="button" class="bm-heading" :title="item.title"
          :aria-expanded="item.children.length ? open.has(item.value) : undefined"
          :aria-current="item.value === active ? 'page' : undefined"
          @click="toggle(item)"
        >
          <span>{{ item.label }}</span>
          <small v-if="item.status">{{ item.status }}</small>
        </button>
        <div :ref="element => setHost(item.value, element)" class="bm-actions" />
      </div>
      <div
        v-if="item.children.length" class="bm-fold"
        :inert="!open.has(item.value)" :aria-hidden="!open.has(item.value) ? true : undefined"
      >
        <div class="bm-clip">
          <div class="bm-children" :style="{ height: `${padding * 2 + item.children.length * rowHeight}px` }">
            <svg class="bm-branches" :width="indent" :height="padding * 2 + item.children.length * rowHeight" aria-hidden="true">
              <path :d="`M ${trunk} 0 V ${branchY(item.children.length - 1) - curve}`" />
              <path v-for="(row, index) in item.children" :key="`line-${row.value}`" :d="branch(index)" />
              <path
                v-for="(row, index) in item.children" :key="`active-${row.value}`" class="bm-highlight" :d="reach(index)"
                :style="{ strokeDasharray: length(index), strokeDashoffset: row.value === active ? 0 : length(index) }"
              />
            </svg>
            <div v-for="row in item.children" :key="row.value" class="bm-row bm-chat-row">
              <button
                type="button" class="bm-chat" :title="row.title"
                :aria-current="row.value === active ? 'page' : undefined"
                :tabindex="open.has(item.value) ? 0 : -1" @click="emit('select', row.value)"
              >
                <HugeiconsIcon v-if="row.icon" :icon="row.icon" :size="16" :stroke-width="1.8" aria-hidden="true" />
                <span>{{ row.label }}</span>
              </button>
              <div :ref="element => setHost(row.value, element)" class="bm-actions" />
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
