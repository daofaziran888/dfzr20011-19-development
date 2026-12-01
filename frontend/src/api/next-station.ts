/** 下一站领办凭据手机页接口封装与类型契约（与后端 app/routers/next_station.py 对应）。 */
import { request } from './client'

export interface RangerDir {
  ranger_id: string
  alias?: string | null
  name: string
  phone_id: string
  team_id: string
}

export interface TeamInfo {
  team_id: string
  team_name: string
  shift_task_id?: string
  task_content?: string
  route_ref?: string
  shift_date?: string
}

export interface LocationFix {
  lat: number
  lng: number
  accuracy_m: number
  reported_at?: string
  received_at?: string
  delay_seconds?: number | null
  receipt_late?: boolean
}

export interface ClaimLocation extends LocationFix {
  distance_m: number
  distance_range_m: [number, number]
  distance_method: string
}

export interface ClosureInfo {
  closes_at: string
  seconds_left: number
  closed: boolean
  reason: string
  text: string
}

export interface HoldInfo {
  id: number
  hold_code: string
  station_code: string
  ranger_id: string
  ranger_name: string
  phone_id?: string
  granted_by: string
  granted_at: string
  expires_at: string
  ttl_seconds: number
  remaining_seconds: number | null
  status: string
  reason?: string
}

export interface Credential {
  id: number
  credential_code: string
  token: string
  client_ref?: string | null
  station_code: string
  station_name: string
  marker_code: string
  ranger_id: string
  ranger_name: string
  phone_id: string
  team_id: string
  team_name: string
  shift_task_id: string
  route_ref?: string
  claimed_at: string
  status: '已领办' | '已签到' | string
  claim_location: ClaimLocation
  hold_id?: number | null
  hold_code?: string | null
  checkin_at?: string
}

export interface AssignmentInfo {
  state: string
  team_id: string
  team_name: string
  task_ref?: string
  reassigned_at?: string
  reason: string
}

export interface StationView {
  station_code: string
  name: string
  marker_code: string
  lat: number
  lng: number
  walkable: boolean
  on_shift_route: boolean
  state: 'claimable' | 'held' | 'claimed' | 'reassigned' | 'closed' | string
  state_text: string
  claimable: boolean
  view_only: boolean
  held_for_me: boolean
  mine: boolean
  closure: ClosureInfo | null
  hold: HoldInfo | null
  claim: Credential | null
  assignment: AssignmentInfo | null
  distance_m: number | null
  distance_range_m: [number, number] | null
  distance_text: string | null
  suggested_station_code: string | null
}

export interface IndeterminatePair {
  a_code: string
  b_code: string
  a_distance_m: number
  b_distance_m: number
  a_range_m: [number, number]
  b_range_m: [number, number]
  relation: string
  explanation: string
}

export interface OrderingAnalysis {
  accuracy_m: number
  method: string
  point_estimate_order: string[]
  indeterminate_pairs: IndeterminatePair[]
  highlight_pair: IndeterminatePair | null
  statement: string
  verification: { formula: string; inputs: Record<string, string | number> }
}

export interface NearbyResponse {
  ok: boolean
  server_time: string
  context: {
    team: TeamInfo
    rangers: RangerDir[]
    duty: { duty_id: string; name: string; role: string; phone_id: string }
    scenario_t0?: string
  }
  viewer: RangerDir | null
  location: LocationFix
  distance_method: string
  ordering: OrderingAnalysis
  items: StationView[]
  summary: Record<string, number>
  suggested_alternative: string | null
  message: string
}

export interface ActionEnvelope<T = Record<string, unknown>> {
  ok: boolean
  code: string
  message: string
  [key: string]: unknown
}

export interface MarkResult extends ActionEnvelope {
  mark: {
    id: number
    mark_code: string
    seq: number
    ranger_name: string
    phone_id: string
    station_code: string
    marked_at: string
    location: LocationFix
  }
  station: StationView
}

export interface HoldResult extends ActionEnvelope {
  hold?: HoldInfo
  station?: StationView
}

export interface ClaimResult extends ActionEnvelope {
  credential?: Credential
  station?: StationView
  winner?: {
    ranger_id: string
    ranger_name: string
    phone_id: string
    team_name: string
    credential_code: string
    claimed_at: string
  }
  suggested?: string[]
  alternatives?: string[]
  guide?: string
  hold?: HoldInfo
}

export interface CheckinResult extends ActionEnvelope {
  credential?: Credential
  checkin?: {
    id: number
    checkin_code: string
    credential_code: string
    station_code: string
    ranger_name: string
    checked_in_at: string
  }
}

export interface RecordsResponse {
  ok: boolean
  total: number
  items: Credential[]
  note: string
}

export interface TodoItemClaim {
  station_code: string
  name: string
  credential_code?: string
  ranger_name?: string
  ranger_id?: string
  status?: string
  claimed_at?: string
  team_name?: string
  reason?: string
  view?: StationView
  todo_reason?: string
}

export interface TodoResponse {
  ok: boolean
  server_time: string
  viewer: RangerDir | null
  team: TeamInfo
  counts: Record<string, number>
  groups: {
    todo: Array<StationView & { todo_reason?: string }>
    my_pending_checkin: TodoItemClaim[]
    mine_done: TodoItemClaim[]
    team_claimed_by_others: TodoItemClaim[]
    taken_over_by_other_shift: Array<TodoItemClaim & { team_name: string; reason: string }>
    closed: Array<{ station_code: string; name: string; text: string }>
  }
  rule: string
}

export interface ScenarioStep {
  seq: number
  at: string
  actor: string
  phone_id: string
  name: string
  action: string
  expect_ok: boolean
  result: { ok: boolean; code: string | null; message: string }
}

export interface ScenarioCheck {
  name: string
  passed: boolean
  detail: string
}

export interface ScenarioReport {
  ok: boolean
  title: string
  t0: string
  clock_model: string
  steps: ScenarioStep[]
  checks: ScenarioCheck[]
  checks_passed: number
  checks_total: number
  all_passed: boolean
  outcome: {
    winner_08?: {
      ranger_id: string
      ranger_name: string
      phone_id: string
      credential_code: string
      claimed_at: string
      mark_seq: number
    }
    first_marker_li_attempt_08?: {
      mark_seq: number
      result_code: string
      message: string
      suggested: string[]
    }
    li_switched_to_09?: { credential_code: string; status: string }
    chen_08_checkin?: { checkin_code: string; at: string }
    hold_release?: {
      hold_code: string
      station_code: string
      granted_to: string
      expires_at: string
      released_at: string
      reason: string
    }
    closure_after_15min?: { closes_at: string; event_recorded: boolean }
    records?: { total: number; li: string[]; chen: string[] }
    todo_counts_li?: Record<string, number>
    todo_counts_chen?: Record<string, number>
  }
  final_counts?: Record<string, number>
  error?: string
  traceback?: string
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  if (!response.ok) {
    throw new Error(`接口返回 ${response.status}`)
  }
  return (await response.json()) as T
}

async function getJson<T>(path: string, query: Record<string, string | number | undefined> = {}): Promise<T> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== '') params.set(key, String(value))
  }
  const qs = params.toString()
  const response = await request(`${path}${qs ? `?${qs}` : ''}`)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export function fetchNearby(query: Record<string, string | number | undefined>): Promise<NearbyResponse> {
  return getJson<NearbyResponse>('/api/next-station/nearby', query)
}

export function fetchTodo(rangerId: string): Promise<TodoResponse> {
  return getJson<TodoResponse>('/api/next-station/todo', { ranger_id: rangerId })
}

export function fetchRecords(query: Record<string, string>): Promise<RecordsResponse> {
  return getJson<RecordsResponse>('/api/next-station/records', query)
}

export function markNext(body: Record<string, unknown>): Promise<MarkResult> {
  return postJson<MarkResult>('/api/next-station/marks', body)
}

export function grantHold(body: Record<string, unknown>): Promise<HoldResult> {
  return postJson<HoldResult>('/api/next-station/holds', body)
}

export function releaseHold(body: Record<string, unknown>): Promise<HoldResult> {
  return postJson<HoldResult>('/api/next-station/holds/release', body)
}

export function claimStation(body: Record<string, unknown>): Promise<ClaimResult> {
  return postJson<ClaimResult>('/api/next-station/claims', body)
}

export function checkinCredential(body: Record<string, unknown>): Promise<CheckinResult> {
  return postJson<CheckinResult>('/api/next-station/checkins', body)
}

export function runScenarioDrill(): Promise<ScenarioReport> {
  return postJson<ScenarioReport>('/api/next-station/scenario/run', {})
}

export function resetScenario(): Promise<ActionEnvelope> {
  return postJson<ActionEnvelope>('/api/next-station/scenario/reset', {})
}
