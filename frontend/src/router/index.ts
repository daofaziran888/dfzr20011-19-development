import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import NextStationView from '@/views/NextStationView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 任务派发手机页：下一站领办凭据（必须在 /:moduleKey 动态路由之前）。
    { path: '/dispatch/nearby', name: 'next-station', component: NextStationView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
