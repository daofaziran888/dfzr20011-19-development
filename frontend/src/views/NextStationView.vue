<template>
  <section class="ns-page" data-testid="next-station-page">
    <header class="ns-header">
      <div class="ns-header-text">
        <p class="ns-eyebrow">任务派发 · 当班巡护手机页</p>
        <h2>下一站领办凭据</h2>
        <p class="ns-sub">
          {{ nearby?.context.team.team_name ?? '淠河A段原班巡护组' }}
          <span v-if="nearby?.context.team.shift_task_id">· {{ nearby.context.team.shift_task_id }}</span>
        </p>
      </div>
      <RouterLink class="ns-back" to="/dispatch" data-testid="back-to-dispatch">返回任务派发</RouterLink>
    </header>

    <div class="ns-identity" role="group" aria-label="选择手机身份">
      <button
        v-for="item in IDENTITIES"
        :key="item.key"
        type="button"
        :class="['ns-id-btn', { active: identityKey === item.key }]"
        :data-testid="`identity-${item.key}`"
        @click="switchIdentity(item.key)"
      >
        {{ item.label }}
      </button>
    </div>

    <p v-if="banner" :class="['ns-banner', `ns-banner-${banner.kind}`]" role="status" data-testid="ns-banner">
      {{ banner.text }}
    </p>

    <form class="ns-loc" @submit.prevent="loadNearby()">
      <label class="ns-loc-field">
        <span>纬度</span>
        <input v-model="loc.lat" inputmode="decimal" data-testid="loc-lat" placeholder="32.636700" />
      </label>
      <label class="ns-loc-field">
        <span>经度</span>
        <input v-model="loc.lng" inputmode="decimal" data-testid="loc-lng" placeholder="117.263300" />
      </label>
      <label class="ns-loc-field ns-loc-acc">
        <span>定位误差(米)</span>
        <input v-model="loc.accuracy" inputmode="numeric" data-testid="loc-accuracy" />
      </label>
      <button class="btn primary ns-loc-query" type="submit" data-testid="nearby-query" :disabled="loadingNearby">
        {{ loadingNearby ? '检索中…' : '检索附近可走界桩' }}
      </button>
      <button class="btn" type="button" data-testid="use-gps" @click="useGeolocation">浏览器定位</button>
      <button class="btn ghost" type="button" data-testid="fill-drill-fix" @click="fillDrillFix">填入150m演练定位</button>
    </form>

    <div v-if="nearby?.ordering" class="ns-uncertainty" data-testid="uncertainty-note">
      <h3>定位误差与距离先后（保留可验证范围）</h3>
      <p class="ns-unc-statement">{{ nearby.ordering.statement }}</p>
      <ul v-if="nearby.ordering.indeterminate_pairs.length" class="ns-pair-list">
        <li v-for="pair in nearby.ordering.indeterminate_pairs" :key="`${pair.a_code}-${pair.b_code}`">
          <b>{{ pair.a_code }} 站</b> 点估计约 {{ Math.round(pair.a_distance_m) }}m，区间 {{ fmtRange(pair.a_range_m) }}；
          <b>{{ pair.b_code }} 站</b> 点估计约 {{ Math.round(pair.b_distance_m) }}m，区间 {{ fmtRange(pair.b_range_m) }}
          —— 区间重叠，先后不确定
        </li>
      </ul>
      <p class="ns-formula">
        复核算法：{{ nearby.ordering.verification.formula }}；
        输入：误差半径 {{ nearby.ordering.verification.inputs.accuracy_m }}m、
        {{ nearby.ordering.verification.inputs.coordinate_system }}、
        {{ nearby.ordering.verification.inputs.range_model }}。
      </p>
    </div>

    <nav class="ns-tabs" role="tablist">
      <button
        type="button"
        :class="{ active: tab === 'nearby' }"
        data-testid="tab-nearby"
        @click="switchTab('nearby')"
      >
        附近结果<span class="ns-tab-count">{{ nearby?.summary.total ?? 0 }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'todo' }"
        data-testid="tab-todo"
        @click="switchTab('todo')"
      >
        本次待做<span class="ns-tab-count">{{ (todo?.counts.todo ?? 0) + (todo?.counts.my_pending_checkin ?? 0) }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'records' }"
        data-testid="tab-records"
        @click="switchTab('records')"
      >
        已办记录<span class="ns-tab-count">{{ records?.total ?? 0 }}</span>
      </button>
    </nav>

    <!-- ══════════ 附近结果 ══════════ -->
    <div v-if="tab === 'nearby'" class="ns-tab-panel">
      <div class="ns-legend">
        <span><i class="ns-dot ns-dot-claimable"></i>可领取</span>
        <span><i class="ns-dot ns-dot-held"></i>短时保留</span>
        <span><i class="ns-dot ns-dot-claimed"></i>已领办/已签到</span>
        <span><i class="ns-dot ns-dot-reassigned"></i>已改派·仅查看</span>
        <span><i class="ns-dot ns-dot-closed"></i>临时关闭</span>
      </div>

      <article
        v-for="station in nearby?.items ?? []"
        :key="station.station_code"
        class="ns-card"
        :class="`ns-card-${station.state}`"
        :data-testid="`station-card-${station.station_code}`"
        :data-state="station.state"
      >
        <div class="ns-card-top">
          <div class="ns-card-title">
            <h3>{{ station.station_code }} 站 · {{ station.name }}</h3>
            <p class="ns-meta">{{ station.marker_code }} · {{ station.lat.toFixed(6) }}, {{ station.lng.toFixed(6) }}</p>
          </div>
          <span :class="['ns-badge', `ns-badge-${station.state}`]" :data-testid="`state-badge-${station.station_code}`">
            {{ badgeText(station) }}
          </span>
        </div>

        <p v-if="station.distance_text" class="ns-distance" :data-testid="`distance-${station.station_code}`">
          {{ station.distance_text }}
        </p>

        <p v-if="station.closure" class="ns-closure">
          ⏳ {{ station.closure.reason }}；<b>{{ station.closure.text }}</b>
        </p>

        <p class="ns-reason" :data-testid="`reason-${station.station_code}`">{{ station.state_text }}</p>

        <div v-if="station.hold" class="ns-refline" data-testid="hold-info">
          保留单 {{ station.hold.hold_code }}｜{{ station.hold.ranger_name }}｜
          {{ station.hold.status === 'active' ? `剩余 ${station.hold.remaining_seconds} 秒` : station.hold.status }}｜
          到期 {{ station.hold.expires_at }}
        </div>
        <div v-if="station.claim" class="ns-refline" data-testid="claim-info">
          凭据 {{ station.claim.credential_code }}｜领办 {{ station.claim.ranger_name }}｜
          班组 {{ station.claim.team_name }}｜{{ station.claim.status }}
        </div>
        <div v-if="station.assignment" class="ns-refline ns-refline-muted">
          改派去向：{{ station.assignment.team_name }}（{{ station.assignment.task_ref }}）
        </div>

        <div class="ns-card-actions">
          <template v-if="isRanger">
            <button
              type="button"
              class="btn"
              :data-testid="`mark-${station.station_code}`"
              :disabled="busy === `mark-${station.station_code}`"
              @click="actMark(station)"
            >
              {{ busy === `mark-${station.station_code}` ? '标记中…' : '标记为下一站' }}
            </button>
            <button
              v-if="station.claimable"
              type="button"
              class="btn primary"
              :data-testid="`claim-${station.station_code}`"
              :disabled="busy === `claim-${station.station_code}`"
              @click="actClaim(station)"
            >
              {{ busy === `claim-${station.station_code}` ? '领取中…' : station.held_for_me ? '领取保留点·签发凭据' : '领办并取凭据' }}
            </button>
            <button
              v-if="station.claim && station.claim.ranger_id === currentRangerId && station.claim.status !== '已签到'"
              type="button"
              class="btn primary"
              :data-testid="`checkin-${station.station_code}`"
              :disabled="busy === `checkin-${station.claim.credential_code}`"
              @click="actCheckin(station.claim)"
            >
              用凭据签到
            </button>
          </template>
          <span v-if="!station.claimable" class="ns-hint" :data-testid="`hint-${station.station_code}`">
            {{ actionHint(station) }}
          </span>
        </div>
      </article>

      <p v-if="loadingNearby && !nearby" class="ns-loading">正在检索附近界桩…</p>
      <p v-if="nearby && nearby.items.length === 0" class="ns-empty">没有符合条件的界桩，可放宽误差/半径或关键字。</p>
    </div>

    <!-- ══════════ 最新凭据卡片 ══════════ -->
    <section v-if="credential" class="ns-credential" data-testid="credential-card">
      <h3>🎫 下一站领办凭据</h3>
      <dl class="ns-cred-dl">
        <dt>凭据号</dt>
        <dd data-testid="credential-code">{{ credential.credential_code }}</dd>
        <dt>界桩</dt>
        <dd>{{ credential.station_code }} 站 · {{ credential.station_name }}（{{ credential.marker_code }}）</dd>
        <dt>领办人 / 手机</dt>
        <dd>{{ credential.ranger_name }}（{{ credential.phone_id }}）</dd>
        <dt>班组</dt>
        <dd data-testid="credential-team">{{ credential.team_name }}</dd>
        <dt>领取时间</dt>
        <dd>{{ credential.claimed_at }}</dd>
        <dt>领取位置</dt>
        <dd data-testid="credential-location">
          {{ credential.claim_location.lat.toFixed(6) }}, {{ credential.claim_location.lng.toFixed(6) }}；
          定位误差半径 {{ credential.claim_location.accuracy_m }}m；距桩点估计
          {{ credential.claim_location.distance_m }}m，可信区间
          {{ fmtRange(credential.claim_location.distance_range_m) }}
          <template v-if="credential.claim_location.receipt_late">；定位回执迟到 {{ credential.claim_location.delay_seconds }} 秒</template>
        </dd>
        <dt>状态</dt>
        <dd>{{ credential.status }}<span v-if="credential.checkin_at">（签到于 {{ credential.checkin_at }}）</span></dd>
      </dl>
      <button
        v-if="credential.status !== '已签到'"
        type="button"
        class="btn primary ns-cred-checkin"
        data-testid="credential-checkin"
        :disabled="busy === `checkin-${credential.credential_code}`"
        @click="actCheckin(credential)"
      >
        {{ busy === `checkin-${credential.credential_code}` ? '签到中…' : '用此凭据开始巡护签到' }}
      </button>
      <p v-else class="ns-ok-text" data-testid="credential-done">已凭凭据签到，该点计入「本人已走」，不再列入本次待做。</p>
    </section>

    <!-- ══════════ 值守面板 ══════════ -->
    <section v-if="identityKey === 'duty'" class="ns-duty" data-testid="duty-panel">
      <h3>值守操作 · 短时保留</h3>
      <p class="ns-reason">
        值守可为急着去现场的人短时保留一个点；保留有期限，<b>只有巡护员确实领取后才算派给他</b>，
        超时未领取由系统过时释放回可领池。
      </p>
      <form class="ns-duty-form" @submit.prevent="actHold">
        <label class="ns-loc-field">
          <span>界桩</span>
          <select v-model="dutyForm.stationCode" data-testid="duty-station">
            <option v-for="station in dutyStations" :key="station.station_code" :value="station.station_code">
              {{ station.station_code }} 站 · {{ station.name }}
            </option>
          </select>
        </label>
        <label class="ns-loc-field">
          <span>保留给</span>
          <select v-model="dutyForm.rangerId" data-testid="duty-ranger">
            <option value="ranger-li">小李（手机1 / phone-li）</option>
            <option value="ranger-chen">小陈（手机2 / phone-chen）</option>
          </select>
        </label>
        <label class="ns-loc-field ns-loc-acc">
          <span>保留秒数</span>
          <input v-model="dutyForm.ttl" type="number" min="1" max="86400" data-testid="duty-ttl" />
        </label>
        <label class="ns-loc-field ns-duty-reason">
          <span>事由</span>
          <input v-model="dutyForm.reason" data-testid="duty-reason" />
        </label>
        <button class="btn primary" type="submit" data-testid="grant-hold" :disabled="busy === 'hold'">
          {{ busy === 'hold' ? '处理中…' : '授予短时保留' }}
        </button>
      </form>
      <ul class="ns-hold-list" data-testid="active-holds">
        <li v-for="hold in activeHolds" :key="hold.hold_code">
          <span>
            {{ hold.hold_code }}｜{{ hold.station_code }} 站 → {{ hold.ranger_name }}｜
            剩余 {{ hold.remaining_seconds }} 秒｜到期 {{ hold.expires_at }}
          </span>
          <button
            type="button"
            class="link"
            :data-testid="`release-${hold.hold_code}`"
            :disabled="busy === `release-${hold.hold_code}`"
            @click="actRelease(hold)"
          >
            手动释放
          </button>
        </li>
        <li v-if="activeHolds.length === 0" class="ns-muted">当前没有生效中的保留。</li>
      </ul>
    </section>

    <!-- ══════════ 本次待做 ══════════ -->
    <div v-if="tab === 'todo'" class="ns-tab-panel" data-testid="todo-panel">
      <p class="ns-rule">{{ todo?.rule ?? '正在加载待做口径…' }}</p>

      <h4 class="ns-group-title ns-group-todo">待领取 / 待签到（{{ todo?.groups.todo.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.todo ?? []" :key="`todo-${item.station_code}`" class="ns-todo-row" :data-testid="`todo-${item.station_code}`">
        <div>
          <b>{{ item.station_code }} 站 · {{ item.name }}</b>
          <p class="ns-meta">{{ item.todo_reason }}<template v-if="item.distance_text">｜{{ item.distance_text }}</template></p>
        </div>
        <button
          v-if="isRanger && item.claimable"
          type="button"
          class="btn primary ns-small-btn"
          :data-testid="`todo-claim-${item.station_code}`"
          @click="actClaim(item)"
        >
          领取
        </button>
      </div>
      <p v-if="(todo?.groups.todo.length ?? 0) === 0" class="ns-empty">没有待做点位。</p>

      <h4 class="ns-group-title ns-group-pending">我已领待签到（{{ todo?.groups.my_pending_checkin.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.my_pending_checkin ?? []" :key="`pending-${item.credential_code}`" class="ns-todo-row">
        <div>
          <b>{{ item.station_code }} 站</b>
          <p class="ns-meta">{{ item.credential_code }} · {{ item.status }} · {{ item.claimed_at }}</p>
        </div>
        <button
          v-if="item.credential_code"
          type="button"
          class="btn primary ns-small-btn"
          :data-testid="`todo-checkin-${item.station_code}`"
          @click="actCheckin({ credential_code: item.credential_code })"
        >
          签到
        </button>
      </div>

      <h4 class="ns-group-title ns-group-done">本人已走（凭凭据签到，不计本次待做）（{{ todo?.groups.mine_done.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.mine_done ?? []" :key="`done-${item.credential_code}`" class="ns-todo-row ns-todo-done">
        <div>
          <b>{{ item.station_code }} 站 · {{ item.name }}</b>
          <p class="ns-meta">{{ item.credential_code }} · {{ item.status }} · {{ item.claimed_at }}</p>
        </div>
        <span class="ns-done-tag">已走 ✓</span>
      </div>

      <h4 class="ns-group-title ns-group-team">班组他人已领（{{ todo?.groups.team_claimed_by_others.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.team_claimed_by_others ?? []" :key="`team-${item.credential_code}`" class="ns-todo-row">
        <div>
          <b>{{ item.station_code }} 站</b>
          <p class="ns-meta">{{ item.ranger_name }} 已领 · {{ item.credential_code }} · {{ item.status }}</p>
        </div>
        <span class="ns-muted">不在我的待做</span>
      </div>

      <h4 class="ns-group-title ns-group-over">旁班接手（不计本班待做）（{{ todo?.groups.taken_over_by_other_shift.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.taken_over_by_other_shift ?? []" :key="`over-${item.station_code}`" class="ns-todo-row ns-todo-over">
        <div>
          <b>{{ item.station_code }}（甲点）</b>
          <p class="ns-meta">{{ item.team_name }} 接手 · {{ item.reason }}</p>
        </div>
        <span class="ns-view-tag">仅查看</span>
      </div>

      <h4 v-if="(todo?.groups.closed.length ?? 0) > 0" class="ns-group-title ns-group-closed">已临时关闭（{{ todo?.groups.closed.length ?? 0 }}）</h4>
      <div v-for="item in todo?.groups.closed ?? []" :key="`closed-${item.station_code}`" class="ns-todo-row">
        <div><b>{{ item.station_code }} 站</b><p class="ns-meta">{{ item.text }}</p></div>
      </div>
    </div>

    <!-- ══════════ 已办记录 ══════════ -->
    <div v-if="tab === 'records'" class="ns-tab-panel" data-testid="records-panel">
      <form class="ns-rec-filter" @submit.prevent="loadRecords">
        <select v-model="recFilter.rangerId" data-testid="record-ranger">
          <option value="">全部人员</option>
          <option value="ranger-li">小李</option>
          <option value="ranger-chen">小陈</option>
        </select>
        <input v-model="recFilter.keyword" placeholder="站号 / 名称 / 凭据号" data-testid="record-keyword" />
        <select v-model="recFilter.status" data-testid="record-status">
          <option value="">全部状态</option>
          <option value="已领办">已领办</option>
          <option value="已签到">已签到</option>
        </select>
        <button class="btn primary" type="submit" data-testid="record-query">查询已办</button>
      </form>
      <p class="ns-muted ns-rec-note">
        已领过的地点永久保留<b>班组</b>与<b>领取位置</b>；修改这里的筛选或附近页的距离条件，都能查回已办记录。
      </p>
      <article
        v-for="record in records?.items ?? []"
        :key="record.credential_code"
        class="ns-record"
        :data-testid="`record-${record.credential_code}`"
      >
        <div class="ns-record-head">
          <b>{{ record.station_code }} 站 · {{ record.station_name }}</b>
          <span :class="['ns-badge', record.status === '已签到' ? 'ns-badge-claimed' : 'ns-badge-claimable']">{{ record.status }}</span>
        </div>
        <dl class="ns-record-dl">
          <dt>凭据号</dt><dd>{{ record.credential_code }}</dd>
          <dt>领办人</dt><dd>{{ record.ranger_name }}（{{ record.phone_id }}）</dd>
          <dt>班组</dt><dd data-testid="record-team">{{ record.team_name }}</dd>
          <dt>领取时间</dt><dd>{{ record.claimed_at }}</dd>
          <dt>领取位置</dt>
          <dd data-testid="record-location">
            {{ record.claim_location.lat.toFixed(6) }}, {{ record.claim_location.lng.toFixed(6) }}；
            误差 {{ record.claim_location.accuracy_m }}m；距桩 {{ record.claim_location.distance_m }}m
            （区间 {{ fmtRange(record.claim_location.distance_range_m) }}）
          </dd>
          <dt>签到时间</dt><dd>{{ record.checkin_at ?? '尚未签到' }}</dd>
        </dl>
        <button
          v-if="record.status !== '已签到'"
          type="button"
          class="btn primary ns-small-btn"
          :data-testid="`record-checkin-${record.credential_code}`"
          @click="actCheckin(record)"
        >
          用凭据签到
        </button>
      </article>
      <p v-if="(records?.items.length ?? 0) === 0" class="ns-empty">没有符合筛选条件的已办记录。</p>
    </div>

    <!-- ══════════ 场景演练 ══════════ -->
    <section class="ns-drill" data-testid="drill-panel">
      <h3>两部手机竞领 08 · 剧本演练</h3>
      <p class="ns-muted">
        固定剧本（服务端虚拟时钟，可重复）：小李手机1 先标记 08 → 小陈手机2 后标记 08（定位回执迟到、误差 150m）
        → 值守为小李短时保留 08 并超时释放 → 后标记的小陈先到达并领取 08 → 小李改领 09 → 凭据签到、已办留痕。
      </p>
      <div class="ns-drill-actions">
        <button type="button" class="btn primary" data-testid="run-scenario" :disabled="drillRunning" @click="runDrill">
          {{ drillRunning ? '演练运行中…' : '运行完整演练并出报告' }}
        </button>
        <button type="button" class="btn" data-testid="reset-scenario" :disabled="resetting" @click="resetDrill">
          {{ resetting ? '重置中…' : '重置场景数据' }}
        </button>
      </div>
    </section>

    <!-- ══════════ 演练报告弹窗 ══════════ -->
    <div v-if="drillOpen && drill" class="ns-modal-backdrop" data-testid="scenario-modal" @click.self="drillOpen = false">
      <div class="ns-modal" data-testid="scenario-report">
        <header class="ns-modal-head">
          <h3 :class="drill.all_passed ? 'ns-pass-title' : 'ns-fail-title'">
            {{ drill.all_passed ? '演练全部断言通过 ✅' : '演练存在未通过断言 ❌' }}
            <span class="ns-modal-count">{{ drill.checks_passed }}/{{ drill.checks_total }}</span>
          </h3>
          <button type="button" class="link" data-testid="close-scenario" @click="drillOpen = false">关闭</button>
        </header>

        <div class="ns-outcome" data-testid="scenario-outcome">
          <p>
            08 下一站凭据得主：
            <b data-testid="outcome-winner-08">
              {{ drill.outcome.winner_08 ? `${drill.outcome.winner_08.ranger_name}（${drill.outcome.winner_08.phone_id}）${drill.outcome.winner_08.credential_code}` : '—' }}
            </b>
          </p>
          <p>
            第一人小李领 08：
            <b>{{ drill.outcome.first_marker_li_attempt_08?.result_code ?? '—' }}</b>
            <template v-if="drill.outcome.first_marker_li_attempt_08">
              ，引导备选 {{ drill.outcome.first_marker_li_attempt_08.suggested.join('、') || '无' }}
            </template>
          </p>
          <p>
            小李改领 09：<b>{{ drill.outcome.li_switched_to_09?.credential_code ?? '—' }}</b>
            （{{ drill.outcome.li_switched_to_09?.status ?? '—' }}）
          </p>
          <p>
            08 短时保留过时释放：
            <b>{{ drill.outcome.hold_release?.hold_code ?? '—' }}</b>
            （{{ drill.outcome.hold_release?.reason }}，{{ drill.outcome.hold_release?.released_at }}）
          </p>
        </div>

        <ol class="ns-steps">
          <li v-for="step in drill.steps" :key="step.seq" :class="{ 'ns-step-deny': !step.result.ok && step.expect_ok }">
            <div class="ns-step-line">
              <span class="ns-step-at">{{ step.at }}</span>
              <span class="ns-step-name">{{ step.seq }}. {{ step.name }}</span>
              <span :class="['ns-step-code', step.result.ok ? 'ns-code-ok' : 'ns-code-deny']">{{ step.result.code ?? '—' }}</span>
            </div>
            <p class="ns-step-msg">{{ step.result.message }}</p>
          </li>
        </ol>

        <ul class="ns-checks">
          <li v-for="check in drill.checks" :key="check.name" :class="check.passed ? 'ns-check-pass' : 'ns-check-fail'">
            <span>{{ check.passed ? '✓' : '✗' }}</span>
            <span>{{ check.name }}<em v-if="!check.passed">：{{ check.detail }}</em></span>
          </li>
        </ul>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

import {
  checkinCredential,
  claimStation,
  fetchNearby,
  fetchRecords,
  fetchTodo,
  grantHold,
  markNext,
  releaseHold,
  resetScenario,
  runScenarioDrill,
  type Credential,
  type HoldInfo,
  type NearbyResponse,
  type RecordsResponse,
  type ScenarioReport,
  type StationView,
  type TodoResponse,
} from '@/api/next-station'

type IdentityKey = 'li' | 'chen' | 'duty'
type TabKey = 'nearby' | 'todo' | 'records'

interface Identity {
  key: IdentityKey
  label: string
  rangerId: string | null
  phoneId: string
  name: string
}

const IDENTITIES: Identity[] = [
  { key: 'li', label: '小李 · 手机1', rangerId: 'ranger-li', phoneId: 'phone-li', name: '小李' },
  { key: 'chen', label: '小陈 · 手机2', rangerId: 'ranger-chen', phoneId: 'phone-chen', name: '小陈' },
  { key: 'duty', label: '值守 · 周值班', rangerId: null, phoneId: 'duty-console', name: '周值班' },
]

const identityKey = ref<IdentityKey>('li')
const identity = computed<Identity>(() => IDENTITIES.find((item) => item.key === identityKey.value) ?? IDENTITIES[0])
const isRanger = computed(() => identityKey.value !== 'duty')
const currentRangerId = computed(() => identity.value.rangerId ?? '')

const tab = ref<TabKey>('nearby')
const loc = ref({ lat: '32.636700', lng: '117.263300', accuracy: '150' })

const nearby = ref<NearbyResponse | null>(null)
const todo = ref<TodoResponse | null>(null)
const records = ref<RecordsResponse | null>(null)
const credential = ref<Credential | null>(null)

const loadingNearby = ref(false)
const busy = ref('')
const banner = ref<{ kind: 'ok' | 'err' | 'info'; text: string } | null>(null)
let bannerTimer: ReturnType<typeof setTimeout> | null = null

const recFilter = ref({ rangerId: 'ranger-li', keyword: '', status: '' })
const dutyForm = ref({ stationCode: '08', rangerId: 'ranger-li', ttl: '240', reason: '急着去现场的人' })

const drill = ref<ScenarioReport | null>(null)
const drillOpen = ref(false)
const drillRunning = ref(false)
const resetting = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null

const activeHolds = computed<HoldInfo[]>(() => {
  const out: HoldInfo[] = []
  for (const station of nearby.value?.items ?? []) {
    if (station.hold && station.hold.status === 'active') out.push(station.hold)
  }
  return out
})
const dutyStations = computed<StationView[]>(() => nearby.value?.items ?? [])

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请稍后重试'
}

function notify(kind: 'ok' | 'err' | 'info', text: string): void {
  banner.value = { kind, text }
  if (bannerTimer) clearTimeout(bannerTimer)
  bannerTimer = setTimeout(() => {
    banner.value = null
  }, 8000)
}

function fmtRange(range: [number, number] | null | undefined): string {
  if (!range) return '—'
  return `${Math.round(range[0])}–${Math.round(range[1])}m`
}

function badgeText(station: StationView): string {
  switch (station.state) {
    case 'claimable':
      return '可领取'
    case 'held':
      return station.held_for_me ? '保留给我' : '短时保留中'
    case 'claimed':
      return station.mine ? '我已领办' : '已被领走'
    case 'reassigned':
      return '已改派·仅查看'
    case 'closed':
      return '临时关闭'
    default:
      return station.state
  }
}

function actionHint(station: StationView): string {
  if (station.state === 'reassigned') return '已改派旁班接手，不能领取'
  if (station.state === 'claimed') {
    return station.mine ? '你已领取，可用凭据签到' : `已由 ${station.claim?.ranger_name ?? '他人'} 领取`
  }
  if (station.state === 'closed') return '已临时关闭，停止领办'
  if (station.state === 'held') {
    return station.held_for_me
      ? '保留给你，点击「领取保留点」签发凭据'
      : `保留给 ${station.hold?.ranger_name ?? '他人'}；可改领 ${station.suggested_station_code ?? '其他可走站'}`
  }
  return ''
}

function locationPayload(): Record<string, number> {
  const accuracy = Number(loc.value.accuracy)
  return {
    lat: Number(loc.value.lat),
    lng: Number(loc.value.lng),
    accuracy_m: Number.isFinite(accuracy) && accuracy > 0 ? accuracy : 150,
  }
}

async function loadNearby(silent = false): Promise<void> {
  if (!silent) loadingNearby.value = true
  try {
    const query: Record<string, string | number | undefined> = {
      lat: loc.value.lat ? Number(loc.value.lat) : undefined,
      lng: loc.value.lng ? Number(loc.value.lng) : undefined,
      accuracy_m: Number(loc.value.accuracy) || 150,
    }
    if (isRanger.value) {
      query.ranger_id = identity.value.rangerId ?? undefined
      query.phone_id = identity.value.phoneId
    }
    nearby.value = await fetchNearby(query)
  } catch (error) {
    if (!silent) notify('err', errorText(error))
  } finally {
    loadingNearby.value = false
  }
}

async function loadTodo(): Promise<void> {
  if (!isRanger.value) {
    todo.value = null
    return
  }
  try {
    todo.value = await fetchTodo(currentRangerId.value)
  } catch {
    // 待做是辅助视图，静默保留旧数据。
  }
}

async function loadRecords(): Promise<void> {
  try {
    records.value = await fetchRecords({
      ranger_id: recFilter.value.rangerId,
      keyword: recFilter.value.keyword,
      status: recFilter.value.status,
    })
  } catch (error) {
    notify('err', errorText(error))
  }
}

async function reloadAll(): Promise<void> {
  await Promise.all([loadNearby(), loadTodo(), loadRecords()])
}

function switchIdentity(key: IdentityKey): void {
  identityKey.value = key
  if (key === 'li') recFilter.value.rangerId = 'ranger-li'
  else if (key === 'chen') recFilter.value.rangerId = 'ranger-chen'
  else recFilter.value.rangerId = ''
  credential.value = null
  void reloadAll()
}

function switchTab(key: TabKey): void {
  tab.value = key
  if (key === 'records') void loadRecords()
  if (key === 'todo') void loadTodo()
}

function fillDrillFix(): void {
  loc.value = { lat: '32.636700', lng: '117.263300', accuracy: '150' }
  void loadNearby()
}

function useGeolocation(): void {
  if (!('geolocation' in navigator)) {
    notify('err', '当前浏览器不支持定位，可手动填入坐标与误差')
    return
  }
  navigator.geolocation.getCurrentPosition(
    (position) => {
      loc.value = {
        lat: position.coords.latitude.toFixed(6),
        lng: position.coords.longitude.toFixed(6),
        accuracy: String(Math.round(position.coords.accuracy)),
      }
      void loadNearby()
    },
    (geoError) => notify('err', `浏览器定位失败：${geoError.message}；可使用「填入150m演练定位」`),
    { enableHighAccuracy: false, timeout: 8000, maximumAge: 30_000 },
  )
}

async function actMark(station: StationView): Promise<void> {
  busy.value = `mark-${station.station_code}`
  try {
    const result = await markNext({
      station_code: station.station_code,
      ranger_id: currentRangerId.value,
      phone_id: identity.value.phoneId,
      location: locationPayload(),
    })
    notify(result.ok ? 'ok' : 'err', result.message)
    await loadNearby(true)
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    busy.value = ''
  }
}

async function actClaim(station: StationView): Promise<void> {
  busy.value = `claim-${station.station_code}`
  try {
    const result = await claimStation({
      station_code: station.station_code,
      ranger_id: currentRangerId.value,
      phone_id: identity.value.phoneId,
      location: locationPayload(),
      client_ref: `ui-${identityKey.value}-${station.station_code}-${Date.now()}`,
    })
    if (result.ok && result.credential) {
      credential.value = result.credential as Credential
      notify('ok', result.message)
    } else {
      notify('err', result.guide ? `${result.message} ${result.guide}` : result.message)
    }
    await Promise.all([loadNearby(true), loadTodo(), loadRecords()])
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    busy.value = ''
  }
}

async function actCheckin(target: { credential_code?: string } | null | undefined): Promise<void> {
  const code = target?.credential_code
  if (!code) return
  busy.value = `checkin-${code}`
  try {
    const result = await checkinCredential({ credential_code: code, location: locationPayload() })
    if (result.ok && result.credential) {
      credential.value = result.credential as Credential
      notify('ok', result.message)
    } else {
      notify('err', result.message)
    }
    await Promise.all([loadNearby(true), loadTodo(), loadRecords()])
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    busy.value = ''
  }
}

async function actHold(): Promise<void> {
  busy.value = 'hold'
  try {
    const result = await grantHold({
      station_code: dutyForm.value.stationCode,
      ranger_id: dutyForm.value.rangerId,
      granted_by: identity.value.name,
      ttl_seconds: Number(dutyForm.value.ttl) || 240,
      reason: dutyForm.value.reason,
    })
    notify(result.ok ? 'ok' : 'err', result.message)
    await loadNearby(true)
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    busy.value = ''
  }
}

async function actRelease(hold: HoldInfo): Promise<void> {
  busy.value = `release-${hold.hold_code}`
  try {
    const result = await releaseHold({ hold_code: hold.hold_code, released_by: identity.value.name })
    notify(result.ok ? 'ok' : 'err', result.message)
    await loadNearby(true)
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    busy.value = ''
  }
}

async function runDrill(): Promise<void> {
  drillRunning.value = true
  try {
    drill.value = await runScenarioDrill()
    drillOpen.value = true
    await reloadAll()
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    drillRunning.value = false
  }
}

async function resetDrill(): Promise<void> {
  resetting.value = true
  try {
    await resetScenario()
    credential.value = null
    notify('info', '场景数据已重置为 2026-12-01 09:00 初始剧本')
    await reloadAll()
  } catch (error) {
    notify('err', errorText(error))
  } finally {
    resetting.value = false
  }
}

onMounted(() => {
  void reloadAll()
  pollTimer = setInterval(() => {
    void loadNearby(true)
  }, 5000)
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
  if (bannerTimer) clearTimeout(bannerTimer)
})
</script>

<style scoped>
.ns-page {
  max-width: 580px;
  margin: 0 auto;
  padding-bottom: 40px;
  font-size: 14px;
}
.ns-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin: 8px 0 14px;
}
.ns-eyebrow {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--muted, #50665e);
  letter-spacing: 0.08em;
}
.ns-header h2 {
  margin: 0;
  font-size: 24px;
  letter-spacing: -0.02em;
}
.ns-sub {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--muted, #50665e);
}
.ns-back {
  flex: none;
  font-size: 13px;
  color: #175849;
  text-decoration: none;
  border: 1px solid var(--border, #cfdbd5);
  background: #fff;
  border-radius: 8px;
  padding: 8px 12px;
}
.ns-identity {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 10px;
  padding: 5px;
  margin-bottom: 12px;
}
.ns-id-btn {
  border: none;
  background: transparent;
  border-radius: 7px;
  padding: 9px 6px;
  font-size: 13px;
  color: #344e40;
  cursor: pointer;
  min-height: 40px;
}
.ns-id-btn.active {
  background: #175849;
  color: #fff;
  font-weight: 700;
}
.ns-banner {
  border-radius: 9px;
  padding: 10px 12px;
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.55;
  border: 1px solid transparent;
}
.ns-banner-ok { background: #eaf5ee; border-color: #bfe0cb; color: #166534; }
.ns-banner-err { background: #fdeceb; border-color: #f3c2bd; color: #b42318; }
.ns-banner-info { background: #eef3f0; border-color: #cfdbd5; color: #344e40; }

.ns-loc {
  display: grid;
  grid-template-columns: 1fr 1fr 0.8fr;
  gap: 8px;
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 12px;
}
.ns-loc-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted, #50665e); }
.ns-loc-field input, .ns-rec-filter input, .ns-rec-filter select, .ns-duty-form select, .ns-duty-form input {
  border: 1px solid #9eafa4;
  border-radius: 7px;
  padding: 8px 9px;
  font: inherit;
  width: 100%;
  background: #fff;
  color: #192e27;
}
.ns-loc-query { grid-column: 1 / -1; }
.ns-loc .btn { min-height: 38px; }
.ns-loc .btn:not(.primary) { grid-column: span 1; }
.ns-loc .btn.ghost { grid-column: 1 / -1; }

.ns-uncertainty {
  background: #fff8ec;
  border: 1px solid #ecd9b8;
  border-radius: 12px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.ns-uncertainty h3 { margin: 0 0 6px; font-size: 15px; color: #8a5a17; }
.ns-unc-statement { margin: 0 0 8px; line-height: 1.6; font-size: 13px; color: #5c4419; }
.ns-pair-list { margin: 0 0 8px; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
.ns-pair-list li { font-size: 12.5px; line-height: 1.55; color: #5c4419; }
.ns-formula { margin: 0; font-size: 11.5px; color: #8a6d3b; line-height: 1.5; word-break: break-all; }

.ns-tabs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
  border-bottom: 2px solid var(--border, #cfdbd5);
  margin-bottom: 12px;
}
.ns-tabs button {
  border: none;
  background: transparent;
  padding: 10px 4px;
  font-size: 14px;
  color: var(--muted, #50665e);
  cursor: pointer;
  border-bottom: 3px solid transparent;
  margin-bottom: -2px;
  min-height: 44px;
}
.ns-tabs button.active { color: #175849; font-weight: 700; border-bottom-color: #175849; }
.ns-tab-count {
  display: inline-block;
  margin-left: 4px;
  background: #e6ede7;
  color: #344e40;
  border-radius: 10px;
  font-size: 11px;
  padding: 1px 7px;
}
.ns-tabs button.active .ns-tab-count { background: #175849; color: #fff; }

.ns-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: var(--muted, #50665e);
  margin-bottom: 10px;
}
.ns-legend span { display: inline-flex; align-items: center; gap: 4px; }
.ns-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.ns-dot-claimable { background: #16a34a; }
.ns-dot-held { background: #d97706; }
.ns-dot-claimed { background: #64748b; }
.ns-dot-reassigned { background: #94a3b8; }
.ns-dot-closed { background: #b42318; }

.ns-card {
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-left-width: 5px;
  border-radius: 12px;
  padding: 13px 14px;
  margin-bottom: 10px;
}
.ns-card-claimable { border-left-color: #16a34a; }
.ns-card-held { border-left-color: #d97706; }
.ns-card-claimed { border-left-color: #64748b; }
.ns-card-reassigned { border-left-color: #94a3b8; background: #f8faf8; }
.ns-card-closed { border-left-color: #b42318; }
.ns-card-top { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; }
.ns-card-title h3 { margin: 0; font-size: 16px; line-height: 1.35; }
.ns-meta { margin: 3px 0 0; font-size: 12px; color: var(--muted, #50665e); word-break: break-all; }
.ns-badge {
  flex: none;
  font-size: 12px;
  font-weight: 700;
  border-radius: 999px;
  padding: 4px 10px;
  white-space: nowrap;
}
.ns-badge-claimable { background: #e7f6ec; color: #166534; }
.ns-badge-held { background: #fdf1e0; color: #9a5b06; }
.ns-badge-claimed { background: #e8edf0; color: #475569; }
.ns-badge-reassigned { background: #eef1f3; color: #64748b; }
.ns-badge-closed { background: #fdeceb; color: #b42318; }
.ns-distance { margin: 8px 0 4px; font-size: 13px; color: #234; line-height: 1.5; }
.ns-closure { margin: 4px 0; font-size: 12.5px; color: #9a5b06; line-height: 1.5; }
.ns-reason { margin: 6px 0; font-size: 13px; line-height: 1.6; color: #33473d; }
.ns-refline {
  font-size: 12px;
  line-height: 1.55;
  background: #f4f7f5;
  border-radius: 7px;
  padding: 6px 9px;
  margin: 5px 0;
  color: #344e40;
  word-break: break-all;
}
.ns-refline-muted { color: var(--muted, #50665e); }
.ns-card-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; }
.ns-card-actions .btn { min-height: 38px; padding: 7px 13px; font-size: 13px; }
.ns-hint { font-size: 12.5px; color: var(--muted, #50665e); line-height: 1.5; }
.ns-loading, .ns-empty { text-align: center; color: var(--muted, #50665e); padding: 18px 0; font-size: 13px; }

.ns-credential {
  background: linear-gradient(135deg, #173c32, #1f6f54);
  color: #f1f7f3;
  border-radius: 14px;
  padding: 16px 18px;
  margin: 14px 0;
  box-shadow: 0 10px 26px rgb(23 60 50 / 22%);
}
.ns-credential h3 { margin: 0 0 10px; font-size: 17px; }
.ns-cred-dl { display: grid; grid-template-columns: 76px 1fr; gap: 6px 10px; margin: 0 0 12px; font-size: 13px; }
.ns-cred-dl dt { color: #b9d2c5; }
.ns-cred-dl dd { margin: 0; line-height: 1.5; word-break: break-all; }
.ns-cred-checkin { width: 100%; }
.ns-ok-text { margin: 0; color: #bfe8cf; font-size: 13px; line-height: 1.6; }

.ns-duty {
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 12px;
  padding: 14px;
  margin: 14px 0;
}
.ns-duty h3 { margin: 0 0 6px; font-size: 16px; }
.ns-duty-form { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; align-items: end; }
.ns-duty-reason { grid-column: 1 / -1; }
.ns-duty-form .btn { grid-column: 1 / -1; min-height: 40px; }
.ns-hold-list { list-style: none; margin: 12px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.ns-hold-list li {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  background: #fdf6ea;
  border: 1px solid #ecd9b8;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  line-height: 1.5;
}

.ns-rule {
  background: #eef3f0;
  border-radius: 9px;
  padding: 10px 12px;
  font-size: 12.5px;
  line-height: 1.6;
  color: #344e40;
  margin: 0 0 12px;
}
.ns-group-title { font-size: 14px; margin: 16px 0 8px; padding-left: 9px; border-left: 4px solid #175849; }
.ns-group-pending { border-left-color: #d97706; }
.ns-group-done { border-left-color: #16a34a; }
.ns-group-team { border-left-color: #64748b; }
.ns-group-over { border-left-color: #94a3b8; }
.ns-group-closed { border-left-color: #b42318; }
.ns-todo-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 7px;
}
.ns-todo-row p { margin: 3px 0 0; }
.ns-todo-done { background: #f2f9f4; }
.ns-todo-over { background: #f7f8f7; }
.ns-small-btn { min-height: 34px; padding: 5px 14px; font-size: 13px; flex: none; }
.ns-done-tag { color: #166534; font-weight: 700; font-size: 13px; flex: none; }
.ns-view-tag { color: #64748b; font-size: 12px; flex: none; }
.ns-muted { color: var(--muted, #50665e); font-size: 12.5px; }

.ns-rec-filter {
  display: grid;
  grid-template-columns: 120px 1fr 110px auto;
  gap: 8px;
  margin-bottom: 8px;
}
.ns-rec-filter .btn { min-height: 38px; }
.ns-rec-note { margin: 0 0 12px; line-height: 1.6; }
.ns-record {
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 12px;
  padding: 12px 14px;
  margin-bottom: 10px;
}
.ns-record-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.ns-record-dl { display: grid; grid-template-columns: 70px 1fr; gap: 5px 10px; margin: 0 0 10px; font-size: 12.5px; }
.ns-record-dl dt { color: var(--muted, #50665e); }
.ns-record-dl dd { margin: 0; line-height: 1.5; word-break: break-all; }

.ns-drill {
  margin-top: 18px;
  border: 1px dashed #708c70;
  border-radius: 12px;
  padding: 14px;
  background: #f4f8f4;
}
.ns-drill h3 { margin: 0 0 6px; font-size: 16px; }
.ns-drill-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }

.ns-modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgb(15 23 42 / 45%);
  display: grid;
  place-items: center;
  padding: 16px;
  z-index: 50;
}
.ns-modal {
  width: min(680px, 100%);
  max-height: 88vh;
  overflow: auto;
  background: #fff;
  border-radius: 14px;
  padding: 18px;
  box-shadow: 0 24px 60px rgb(15 23 42 / 28%);
}
.ns-modal-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.ns-modal-head h3 { margin: 0; font-size: 17px; }
.ns-pass-title { color: #166534; }
.ns-fail-title { color: #b42318; }
.ns-modal-count { font-size: 13px; color: var(--muted, #50665e); margin-left: 8px; }
.ns-outcome {
  background: #f2f7f4;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 10px;
  padding: 10px 14px;
  margin: 12px 0;
  font-size: 13px;
  line-height: 1.9;
}
.ns-outcome p { margin: 0; }
.ns-steps { list-style: none; margin: 0 0 12px; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.ns-steps li { border: 1px solid var(--border, #cfdbd5); border-radius: 9px; padding: 8px 11px; }
.ns-steps li.ns-step-deny { border-color: #f0c4bf; background: #fdf3f2; }
.ns-step-line { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.ns-step-at { font-family: monospace; font-size: 12px; color: var(--muted, #50665e); }
.ns-step-name { font-size: 13px; font-weight: 600; flex: 1; min-width: 200px; }
.ns-step-code { font-size: 11.5px; border-radius: 6px; padding: 2px 8px; font-family: monospace; }
.ns-code-ok { background: #e7f6ec; color: #166534; }
.ns-code-deny { background: #fdeceb; color: #b42318; }
.ns-step-msg { margin: 4px 0 0; font-size: 12.5px; color: #445; line-height: 1.55; }
.ns-checks { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: 1fr; gap: 4px; }
.ns-checks li { display: flex; gap: 7px; font-size: 12.5px; line-height: 1.5; }
.ns-check-pass { color: #166534; }
.ns-check-fail { color: #b42318; font-weight: 600; }
.ns-checks em { font-style: normal; font-weight: 400; }

@media (max-width: 560px) {
  .ns-loc { grid-template-columns: 1fr 1fr; }
  .ns-loc-acc { grid-column: 1 / -1; }
  .ns-rec-filter { grid-template-columns: 1fr 1fr; }
  .ns-rec-filter .btn { grid-column: 1 / -1; }
  .ns-duty-form { grid-template-columns: 1fr; }
  .ns-header h2 { font-size: 21px; }
}
</style>
