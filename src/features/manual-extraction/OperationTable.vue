<script setup lang="ts">
import type { OperationRow } from '@/domain/manual';

defineProps<{ rows: OperationRow[] }>();
</script>

<template>
  <div class="mp-table-wrap mp-table-scroll">
    <table class="mp-table">
      <thead>
        <tr>
          <th>目标设备</th>
          <th>操作变量</th>
          <th>操作值域</th>
          <th>操作前提</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="(row, index) in rows"
          :key="`${row.targetDevice}-${row.operationVariable}-${index}`"
          :class="{ 'mp-op-trip': row.isTrip }"
        >
          <td>
            <b>{{ row.targetDevice }}</b>
            <span v-if="row.isTrip" class="mp-tag write">跳闸</span>
          </td>
          <td>{{ row.operationVariable }}</td>
          <td>{{ row.operationRange }}</td>
          <td class="mp-op-precondition">{{ row.precondition || '—' }}</td>
        </tr>
        <tr v-if="!rows.length">
          <td colspan="4" class="mp-empty">暂无业务逻辑抽取结果</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
