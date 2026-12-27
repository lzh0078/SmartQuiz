<template>
  <div class="view-skeleton" aria-busy="true" aria-label="内容加载中">
    <div v-if="cards > 0" class="view-skeleton-cards">
      <el-skeleton
        v-for="item in cards"
        :key="item"
        animated
        :rows="rows"
        class="view-skeleton-card"
      />
    </div>
    <el-skeleton v-else animated :rows="rows" />
  </div>
</template>

<script setup>
// 6.9.63 P3：页面级骨架屏占位，替代纯 loading 遮罩/空白等待。
defineProps({
  rows: { type: Number, default: 4 },
  cards: { type: Number, default: 0 },
})
</script>

<style scoped>
.view-skeleton {
  padding: 4px 0;
}

.view-skeleton-cards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.view-skeleton-card {
  padding: 8px;
  border-radius: 8px;
}

@media (max-width: 768px) {
  .view-skeleton-cards {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
