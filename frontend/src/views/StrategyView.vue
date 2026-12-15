<script setup>
import { computed, h, onMounted, ref } from "vue";
import {
  NAlert,
  NButton,
  NDataTable,
  NEmpty,
  NModal,
  NPopconfirm,
  NSelect,
  NSpin,
  NTabPane,
  NTabs,
  NTag,
  NTooltip,
  useMessage,
} from "naive-ui";
import {
  ArrowDownUp,
  ArrowUpRight,
  Check,
  CirclePlus,
  Pencil,
  RefreshCw,
  Trash2,
  Wallet,
  X,
} from "@lucide/vue";
import TradeEntry from "../components/TradeEntry.vue";
import {
  createCashEvent,
  deleteCashEvent,
  deleteTransaction,
  getCashEvents,
  getStrategyAccount,
  getStrategyAccounts,
  getStrategySignals,
  getTransactions,
  getStrategyGroups,
  refreshPrices,
  refreshStrategySignals,
  updatePortfolioRules,
  updateStrategyGroups,
} from "../api/client";

const message = useMessage();
const accounts = ref([]),
  accountId = ref(null),
  account = ref(null),
  transactions = ref([]),
  events = ref([]),
  signals = ref(null);
const loading = ref(true),
  pageError = ref(""),
  refreshing = ref(false),
  analyzing = ref(false),
  removing = ref(false);
const tradeOpen = ref(false),
  editing = ref(null),
  selectedInstrument = ref(null),
  cashOpen = ref(false),
  savingCash = ref(false);
const cashError = ref(""),
  cashForm = ref({}),
  activeTab = ref("holdings"),
  showAll = ref(false);
const limitForm = ref({ min_cash_pct: null, etf_budget_pct: null }),
  savingLimits = ref(false),
  limitError = ref("");
const groupsForm = ref({
  buy_targets: [6, 9, 12],
  sell_keeps: [9, 6, 2],
  groups: [{ name: "default", buy: [5.1, 5.6, 6], sell: [4.9, 4.6, 4.2] }],
  watchlist_groups: [],
});
const savingGroups = ref(false),
  groupsError = ref("");
const money = (value) =>
  value == null
    ? "--"
    : new Intl.NumberFormat("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(value);
const percent = (value) => (value == null ? "--" : `${value.toFixed(2)}%`);
const today = () => new Date().toLocaleDateString("sv-SE");
const kindNames = {
  deposit: "转入",
  withdrawal: "转出",
  dividend: "现金分红",
  fee: "税费扣款",
  shares: "送转调整",
};
const errorText = (error) =>
  typeof error.response?.data?.detail === "string"
    ? error.response.data.detail
    : "服务暂不可用，请重试";
const rows = computed(
  () =>
    account.value?.holdings.filter(
      (h) => showAll.value || h.quantity > 0 || h.code === "sh512890",
    ) || [],
);
const sleeveNames = { grid: "红利网格", rsi: "周线 RSI6", other: "仅记账" };
const holdingSort = ref(null);

function holdingSortValue(row, key) {
  if (key === "sleeve") return sleeveNames[row.sleeve] || "";
  return row[key];
}

const sortedRows = computed(() => {
  const list = rows.value.slice();
  const columnKey = holdingSort.value?.columnKey;
  const order = holdingSort.value?.order;
  if (!columnKey || !order) return list;
  const direction = order === "descend" ? -1 : 1;
  return list.sort((left, right) => {
    const leftValue = holdingSortValue(left, columnKey);
    const rightValue = holdingSortValue(right, columnKey);
    const leftMissing = leftValue == null || leftValue === "";
    const rightMissing = rightValue == null || rightValue === "";
    if (leftMissing || rightMissing) {
      if (leftMissing && rightMissing) return 0;
      return leftMissing ? 1 : -1;
    }
    const compared =
      typeof leftValue === "number" && typeof rightValue === "number"
        ? leftValue - rightValue
        : String(leftValue).localeCompare(String(rightValue), "zh-CN");
    return compared * direction;
  });
});

function onHoldingSort(state) {
  holdingSort.value = Array.isArray(state) ? state[0] || null : state;
}
const stockCapPct = computed(() => {
  const cash = Number(limitForm.value.min_cash_pct);
  const etf = Number(limitForm.value.etf_budget_pct);
  if (!Number.isFinite(cash) || !Number.isFinite(etf)) return null;
  return Math.round((100 - cash - etf) * 100) / 100;
});
const canSaveLimits = computed(() => {
  const cash = Number(limitForm.value.min_cash_pct);
  const etf = Number(limitForm.value.etf_budget_pct);
  return (
    !savingLimits.value &&
    cash >= 0 &&
    cash <= 100 &&
    etf > 0 &&
    etf <= 100 &&
    cash + etf <= 100
  );
});

function asTriple(values) {
  return (values || []).map((value) => Number(value));
}

function triplesIncreasing(values, minExclusive = 0) {
  const [a, b, c] = asTriple(values);
  return (
    Number.isFinite(a) &&
    Number.isFinite(b) &&
    Number.isFinite(c) &&
    a > minExclusive &&
    a < b &&
    b < c
  );
}

function triplesDecreasing(values) {
  const [a, b, c] = asTriple(values);
  return (
    Number.isFinite(a) &&
    Number.isFinite(b) &&
    Number.isFinite(c) &&
    a > b &&
    b > c &&
    c >= 0
  );
}

const canSaveGroups = computed(() => {
  if (savingGroups.value) return false;
  const buyTargets = asTriple(groupsForm.value.buy_targets);
  const sellKeeps = asTriple(groupsForm.value.sell_keeps);
  if (!triplesIncreasing(buyTargets) || !triplesDecreasing(sellKeeps)) return false;
  if (!(buyTargets[2] > sellKeeps[0])) return false;
  const names = new Set();
  for (const row of groupsForm.value.groups) {
    const name = String(row.name || "").trim();
    if (!name || names.has(name)) return false;
    names.add(name);
    if (!triplesIncreasing(row.buy) || !triplesDecreasing(row.sell)) return false;
    if (!(Number(row.sell[0]) < Number(row.buy[0]))) return false;
  }
  return names.has("default");
});

function syncGroups(payload) {
  groupsForm.value = {
    buy_targets: [...payload.buy_targets],
    sell_keeps: [...payload.sell_keeps],
    groups: payload.groups.map((row) => ({
      name: row.name,
      buy: [...row.buy],
      sell: [...row.sell],
    })),
    watchlist_groups: [...(payload.watchlist_groups || [])],
  };
}

function addGroupRow() {
  const known = groupsForm.value.watchlist_groups.find(
    (name) => !groupsForm.value.groups.some((row) => row.name === name),
  );
  const fallback = groupsForm.value.groups.find((row) => row.name === "default");
  groupsForm.value.groups.push({
    name: known || "",
    buy: [...(fallback?.buy || [5.1, 5.6, 6])],
    sell: [...(fallback?.sell || [4.9, 4.6, 4.2])],
  });
  groupsError.value = "";
}

function removeGroupRow(index) {
  const row = groupsForm.value.groups[index];
  if (!row || row.name === "default") return;
  groupsForm.value.groups.splice(index, 1);
  groupsError.value = "";
}
const allocations = computed(() => {
  const a = account.value;
  if (!a?.equity) return [];
  return [
    ["现金", a.cash, "#63e2b7"],
    [
      "红利个股",
      a.holdings
        .filter((h) => h.sleeve === "grid")
        .reduce((n, h) => n + (h.market_value || 0), 0),
      "#7caff1",
    ],
    [
      "红利低波ETF",
      a.holdings
        .filter((h) => h.sleeve === "rsi")
        .reduce((n, h) => n + (h.market_value || 0), 0),
      "#e5c76b",
    ],
    [
      "其他ETF",
      a.holdings
        .filter((h) => h.sleeve === "other")
        .reduce((n, h) => n + (h.market_value || 0), 0),
      "#e799a5",
    ],
  ].map(([name, value, color]) => ({
    name,
    value,
    color,
    pct: (value / a.equity) * 100,
  }));
});
const iconButton = (icon, title, onClick) =>
  h(
    NTooltip,
    {},
    {
      trigger: () =>
        h(
          NButton,
          {
            quaternary: true,
            size: "small",
            "aria-label": title,
            onClick,
            disabled: removing.value,
          },
          { icon: () => h(icon, { size: 16 }) },
        ),
      default: () => title,
    },
  );
const deleteButton = (title, action) =>
  h(
    NPopconfirm,
    { onPositiveClick: action, positiveText: "删除", negativeText: "取消" },
    {
      trigger: () =>
        h(
          NButton,
          {
            quaternary: true,
            size: "small",
            "aria-label": title,
            title,
            disabled: removing.value,
          },
          { icon: () => h(Trash2, { size: 16 }) },
        ),
      default: () => "删除这条记录并重算余额？",
    },
  );
const holdingColumns = [
  {
    title: "证券",
    key: "name",
    sorter: true,
    width: 192,
    fixed: "left",
    render: (row) =>
      h("div", [
        h("div", { class: "security-name" }, row.name),
        h("div", { class: "security-code" }, row.code.slice(2)),
      ]),
  },
  {
    title: "实际股数 / 份额",
    key: "quantity",
    sorter: true,
    align: "right",
    width: 140,
    render: (r) => r.quantity.toLocaleString("zh-CN"),
  },
  {
    title: "参考价",
    key: "price",
    sorter: true,
    align: "right",
    width: 110,
    render: (r) =>
      r.price == null ? "--" : r.price.toFixed(r.sleeve === "grid" ? 2 : 3),
  },
  {
    title: "市值（元）",
    key: "market_value",
    sorter: true,
    align: "right",
    width: 144,
    render: (r) => money(r.market_value),
  },
  {
    title: "资产占比",
    key: "weight",
    sorter: true,
    align: "right",
    width: 100,
    render: (r) => percent(r.weight),
  },
  {
    title: "策略",
    key: "sleeve",
    sorter: true,
    width: 115,
    render: (r) =>
      h(
        NTag,
        {
          size: "small",
          bordered: false,
          type:
            r.sleeve === "grid"
              ? "info"
              : r.sleeve === "rsi"
                ? "warning"
                : "default",
        },
        {
          default: () =>
            ({ grid: "红利网格", rsi: "周线 RSI6", other: "仅记账" })[r.sleeve],
        },
      ),
  },
  {
    title: "行情日期",
    key: "price_date",
    sorter: true,
    width: 110,
    render: (r) => r.price_date || "--",
  },
  {
    title: "",
    key: "actions",
    width: 52,
    render: (r) =>
      iconButton(CirclePlus, `录入${r.name}成交`, () =>
        openTrade(null, r.instrument_id),
      ),
  },
];
const transactionColumns = [
  { title: "日期", key: "trade_date", width: 112 },
  { title: "证券", key: "instrument_name", width: 148 },
  {
    title: "方向",
    key: "side",
    width: 72,
    render: (r) =>
      h(
        "span",
        { class: r.side === "buy" ? "positive" : "negative" },
        r.side === "buy" ? "买入" : "卖出",
      ),
  },
  { title: "数量", key: "quantity", width: 100, align: "right" },
  { title: "价格", key: "price", width: 94, align: "right" },
  {
    title: "成交金额",
    key: "amount",
    width: 122,
    align: "right",
    render: (r) => money(r.amount),
  },
  {
    title: "税费",
    key: "fee",
    width: 80,
    align: "right",
    render: (r) => money(r.fee),
  },
  { title: "备注", key: "note", width: 160, ellipsis: { tooltip: true } },
  {
    title: "",
    key: "actions",
    width: 84,
    render: (r) =>
      h("div", { class: "row-tools" }, [
        iconButton(Pencil, "修改成交", () => openTrade(r)),
        deleteButton("删除成交", () => remove("transaction", r.id)),
      ]),
  },
];
const cashColumns = [
  { title: "日期", key: "event_date", width: 110 },
  { title: "类型", key: "kind", width: 116, render: (r) => kindNames[r.kind] },
  {
    title: "证券",
    key: "instrument_id",
    width: 150,
    render: (r) =>
      account.value?.holdings.find((h) => h.instrument_id === r.instrument_id)
        ?.name || "--",
  },
  {
    title: "金额 / 股数变动",
    key: "amount",
    width: 160,
    align: "right",
    render: (r) =>
      r.kind === "shares"
        ? `${r.quantity > 0 ? "+" : ""}${r.quantity} 股`
        : `${["withdrawal", "fee"].includes(r.kind) ? "-" : "+"}${money(r.amount)}`,
  },
  { title: "备注", key: "note", width: 180 },
  {
    title: "",
    key: "actions",
    width: 52,
    render: (r) => deleteButton("删除资金记录", () => remove("cash", r.id)),
  },
];
const signalColumns = [
  { title: "证券", key: "stock.name", width: 140, render: (r) => r.stock.name },
  {
    title: "股息率",
    key: "stock.dividend_yield",
    width: 96,
    align: "right",
    render: (r) =>
      r.stock.dividend_available ? percent(r.stock.dividend_yield) : "--",
  },
  {
    title: "信号",
    key: "action",
    width: 100,
    render: (r) =>
      ({ BUY: "买入", SELL: "卖出", HOLD: "维持", HOLD_BAND: "持有带" })[
        r.action
      ],
  },
  {
    title: "目标占比",
    key: "target_shares",
    width: 100,
    align: "right",
    render: (r) => percent(r.target_shares * r.share_value_pct),
  },
  { title: "判定", key: "band_label", minWidth: 280 },
];

function syncLimits(current) {
  limitForm.value = {
    min_cash_pct: current.min_cash_pct,
    etf_budget_pct: current.etf_budget_pct,
  };
}

async function load({ quiet = false } = {}) {
  if (!accountId.value) return;
  if (!quiet) loading.value = true;
  pageError.value = "";
  try {
    const [a, t, e, s, g] = await Promise.all([
      getStrategyAccount(accountId.value),
      getTransactions({ account_id: accountId.value }),
      getCashEvents(accountId.value),
      getStrategySignals(accountId.value),
      getStrategyGroups(),
    ]);
    account.value = a;
    syncLimits(a);
    syncGroups(g);
    transactions.value = t;
    events.value = e;
    signals.value = s;
  } catch (error) {
    pageError.value = errorText(error);
  } finally {
    loading.value = false;
  }
}

async function saveLimits() {
  if (!canSaveLimits.value) {
    limitError.value =
      "现金底线与资金上限须在有效范围内，资金上限须大于 0，且两者相加不超过 100%";
    return;
  }
  savingLimits.value = true;
  limitError.value = "";
  try {
    await updatePortfolioRules({
      min_cash_pct: Number(limitForm.value.min_cash_pct),
      etf_budget_pct: Number(limitForm.value.etf_budget_pct),
    });
    message.success("策略配置已保存");
    await load({ quiet: true });
  } catch (error) {
    limitError.value = errorText(error);
  } finally {
    savingLimits.value = false;
  }
}

async function saveGroups() {
  if (!canSaveGroups.value) {
    groupsError.value =
      "份数须递增、保留份数须递减且低于满仓；每组买入股息递增、卖出递减，且卖出一档低于买入一档；须保留 default";
    return;
  }
  savingGroups.value = true;
  groupsError.value = "";
  try {
    const saved = await updateStrategyGroups({
      buy_targets: asTriple(groupsForm.value.buy_targets),
      sell_keeps: asTriple(groupsForm.value.sell_keeps),
      groups: groupsForm.value.groups.map((row) => ({
        name: String(row.name).trim(),
        buy: asTriple(row.buy),
        sell: asTriple(row.sell),
      })),
    });
    syncGroups(saved);
    message.success("买卖档位已保存");
  } catch (error) {
    groupsError.value = errorText(error);
  } finally {
    savingGroups.value = false;
  }
}
onMounted(async () => {
  try {
    accounts.value = await getStrategyAccounts();
    accountId.value = accounts.value[0]?.id;
    await load();
  } catch (error) {
    pageError.value = errorText(error);
  } finally {
    loading.value = false;
  }
});
function openTrade(transaction = null, instrumentId = null) {
  editing.value = transaction;
  selectedInstrument.value = instrumentId;
  tradeOpen.value = true;
}
function openCash() {
  cashError.value = "";
  cashForm.value = {
    event_date: today(),
    kind: "deposit",
    amount: "",
    quantity: "",
    instrument_id: "",
    note: "",
    request_id: crypto.randomUUID(),
  };
  cashOpen.value = true;
}
async function saveCash() {
  if (savingCash.value) return;
  savingCash.value = true;
  cashError.value = "";
  try {
    const f = cashForm.value;
    await createCashEvent(accountId.value, {
      ...f,
      instrument_id: ["dividend", "shares"].includes(f.kind)
        ? Number(f.instrument_id)
        : null,
      quantity: f.kind === "shares" ? Number(f.quantity) : 0,
      amount: f.kind === "shares" ? 0 : Number(f.amount),
    });
    cashOpen.value = false;
    message.success("资金记录已保存");
    await load();
  } catch (error) {
    cashError.value = errorText(error);
  } finally {
    savingCash.value = false;
  }
}
async function remove(type, id) {
  removing.value = true;
  try {
    await (type === "cash"
      ? deleteCashEvent(accountId.value, id)
      : deleteTransaction(id));
    message.success("记录已删除，余额已重算");
    await load();
  } catch (error) {
    message.error(errorText(error));
  } finally {
    removing.value = false;
  }
}
async function refresh() {
  refreshing.value = true;
  try {
    const result = await refreshPrices();
    result.fail_count
      ? message.warning(
          `${result.success_count} 项更新，${result.fail_count} 项未更新`,
        )
      : message.success("行情已更新");
    await load();
  } catch (error) {
    message.error(errorText(error));
  } finally {
    refreshing.value = false;
  }
}
async function analyze() {
  analyzing.value = true;
  try {
    signals.value = await refreshStrategySignals(accountId.value);
  } catch (error) {
    message.error(errorText(error));
  } finally {
    analyzing.value = false;
  }
}
</script>

<template>
  <main class="strategy-page">
    <header class="strategy-heading">
      <div>
        <p class="section-label">WEALTH / DIVIDEND ACCOUNT</p>
        <h1>红利账户</h1>
        <div class="account-meta">
          <NSelect
            v-if="accounts.length > 1"
            v-model:value="accountId"
            :options="accounts.map((a) => ({ label: a.name, value: a.id }))"
            @update:value="load"
            style="width: 160px"
          /><span v-else>{{ account?.name || "红利策略" }}</span
          ><span v-if="account">核对日 {{ account.as_of }}</span>
        </div>
      </div>
      <div class="page-actions">
        <NTooltip
          ><template #trigger
            ><NButton
              aria-label="刷新行情"
              :loading="refreshing"
              :disabled="!account"
              @click="refresh"
              ><template #icon
                ><RefreshCw :size="17" /></template></NButton></template
          >刷新行情</NTooltip
        ><NButton :disabled="!account" @click="openCash"
          ><template #icon><Wallet :size="17" /></template>资金记录</NButton
        ><NButton type="primary" :disabled="!account" @click="openTrade()"
          ><template #icon><CirclePlus :size="17" /></template>录入成交</NButton
        >
      </div>
    </header>
    <NAlert v-if="pageError" type="error" :show-icon="false"
      >{{ pageError }}<NButton text @click="load">重试</NButton></NAlert
    >
    <NSpin :show="loading">
      <template v-if="account">
        <NAlert
          v-if="account.valuation_error"
          type="warning"
          style="margin-top: 16px"
          >{{ account.valuation_error }}</NAlert
        >
        <NAlert
          v-if="account.demo"
          type="warning"
          :show-icon="false"
          style="margin-top: 16px"
          >演示账本 · 尚未接入现有交易数据库</NAlert
        >
        <section class="account-metrics" aria-label="账户余额">
          <div>
            <span>总资产（元）</span
            ><strong data-testid="equity">{{ money(account.equity) }}</strong
            ><small>期初 {{ account.opening_date }}</small>
          </div>
          <div>
            <span>可用现金（元）</span
            ><strong class="cash-value" data-testid="cash">{{
              money(account.cash)
            }}</strong
            ><small
              >现金比例
              {{
                account.equity
                  ? percent((account.cash / account.equity) * 100)
                  : "--"
              }}</small
            >
          </div>
          <div>
            <span>登记后收益（元）</span
            ><strong
              :class="
                account.pnl_since_opening > 0
                  ? 'positive'
                  : account.pnl_since_opening < 0
                    ? 'negative'
                    : ''
              "
              >{{ account.pnl_since_opening > 0 ? "+" : ""
              }}{{ money(account.pnl_since_opening) }}</strong
            ><small>起点：期初登记市值</small>
          </div>
        </section>
        <section class="allocation-band" aria-label="资产分布">
          <div
            class="allocation-track"
            role="img"
            :aria-label="
              allocations.map((a) => `${a.name} ${percent(a.pct)}`).join('，')
            "
          >
            <span
              v-for="item in allocations"
              :key="item.name"
              :style="{ width: `${item.pct}%`, background: item.color }"
              :title="`${item.name} ${money(item.value)}元`"
            ></span>
          </div>
          <div class="allocation-legend">
            <span v-for="item in allocations" :key="item.name"
              ><i :style="{ background: item.color }"></i>{{ item.name }}
              <b>{{ percent(item.pct) }}</b></span
            >
          </div>
        </section>
        <p class="strategy-config-title">红利策略配置 · 独立于指数配置</p>
        <section class="limit-band" aria-label="红利策略配置">
          <label class="limit-field">
            <span>现金底线</span>
            <input
              v-model.number="limitForm.min_cash_pct"
              type="number"
              min="0"
              max="100"
              step="0.01"
              :disabled="savingLimits"
              @input="limitError = ''"
            /><span>%</span>
          </label>
          <label class="limit-field">
            <span>512890 资金上限</span>
            <input
              v-model.number="limitForm.etf_budget_pct"
              type="number"
              min="0.01"
              max="100"
              step="0.01"
              :disabled="savingLimits"
              @input="limitError = ''"
            /><span>%</span>
          </label>
          <div>
            <span>个股合计上限</span
            ><b :class="stockCapPct != null && stockCapPct < 0 ? 'negative' : ''">{{
              stockCapPct == null ? "--" : percent(stockCapPct)
            }}</b>
          </div>
          <div class="limit-actions">
            <NButton
              size="small"
              type="primary"
              :loading="savingLimits"
              :disabled="!canSaveLimits"
              @click="saveLimits"
              >保存配置</NButton
            >
          </div>
          <div>
            <span>512890 实际层数</span><b>{{ account.etf_layers }} / 10</b>
          </div>
          <div>
            <span>个股资金余量</span
            ><b>¥ {{ money(account.stock_cash_available) }}</b>
          </div>
        </section>
        <p v-if="limitError" class="limit-error" role="alert">{{ limitError }}</p>
        <p class="strategy-config-title">网格份数与分组买卖股息</p>
        <section class="groups-band" aria-label="网格份数与分组买卖股息">
          <div class="share-row">
            <span>买入目标份数</span>
            <input
              v-for="(_, index) in groupsForm.buy_targets"
              :key="`buy-target-${index}`"
              v-model.number="groupsForm.buy_targets[index]"
              type="number"
              min="0"
              step="1"
              :disabled="savingGroups"
              @input="groupsError = ''"
            />
            <span>卖出保留份数</span>
            <input
              v-for="(_, index) in groupsForm.sell_keeps"
              :key="`sell-keep-${index}`"
              v-model.number="groupsForm.sell_keeps[index]"
              type="number"
              min="0"
              step="1"
              :disabled="savingGroups"
              @input="groupsError = ''"
            />
          </div>
          <div
            v-for="(row, index) in groupsForm.groups"
            :key="`group-${index}`"
            class="group-row"
          >
            <input
              v-model="row.name"
              class="group-name"
              type="text"
              :disabled="savingGroups || row.name === 'default'"
              placeholder="分组"
              @input="groupsError = ''"
            />
            <span>买%</span>
            <input
              v-for="(_, buyIndex) in row.buy"
              :key="`buy-${index}-${buyIndex}`"
              v-model.number="row.buy[buyIndex]"
              type="number"
              min="0"
              max="20"
              step="0.1"
              :disabled="savingGroups"
              @input="groupsError = ''"
            />
            <span>卖%</span>
            <input
              v-for="(_, sellIndex) in row.sell"
              :key="`sell-${index}-${sellIndex}`"
              v-model.number="row.sell[sellIndex]"
              type="number"
              min="0"
              max="20"
              step="0.1"
              :disabled="savingGroups"
              @input="groupsError = ''"
            />
            <NButton
              size="tiny"
              quaternary
              :disabled="savingGroups || row.name === 'default'"
              @click="removeGroupRow(index)"
              >删除</NButton
            >
          </div>
          <div class="group-actions">
            <NButton size="small" :disabled="savingGroups" @click="addGroupRow"
              >添加分组</NButton
            >
            <NButton
              size="small"
              type="primary"
              :loading="savingGroups"
              :disabled="!canSaveGroups"
              @click="saveGroups"
              >保存买卖档</NButton
            >
          </div>
        </section>
        <p v-if="groupsError" class="limit-error" role="alert">{{ groupsError }}</p>
        <NTabs
          v-model:value="activeTab"
          type="line"
          animated
          class="journal-tabs"
        >
          <NTabPane name="holdings" tab="持仓"
            ><div class="table-heading">
              <span
                >{{
                  account.holdings.filter((h) => h.quantity > 0).length
                }}
                项持仓</span
              ><label class="list-toggle"
                ><input
                  v-model="showAll"
                  type="checkbox"
                />显示全部监控证券</label
              >
            </div>
            <NDataTable
              remote
              :columns="holdingColumns"
              :data="sortedRows"
              :row-key="(row) => row.instrument_id"
              :scroll-x="1063"
              :bordered="false"
              size="small"
              @update:sorter="onHoldingSort"
          /></NTabPane>
          <NTabPane name="transactions" :tab="`成交 (${transactions.length})`"
            ><NDataTable
              :columns="transactionColumns"
              :data="transactions"
              :scroll-x="1072"
              :bordered="false"
              :pagination="{ pageSize: 15 }"
              :row-key="(r) => r.id"
              ><template #empty
                ><NEmpty description="暂无登记后成交"
                  ><template #extra
                    ><NButton @click="openTrade()">录入成交</NButton></template
                  ></NEmpty
                ></template
              ></NDataTable
            ></NTabPane
          >
          <NTabPane name="cash" :tab="`资金 (${events.length})`"
            ><NDataTable
              :columns="cashColumns"
              :data="events"
              :scroll-x="870"
              :bordered="false"
              :pagination="{ pageSize: 15 }"
              :row-key="(r) => r.id"
              ><template #empty
                ><NEmpty description="暂无资金变动"
                  ><template #extra
                    ><NButton @click="openCash">资金记录</NButton></template
                  ></NEmpty
                ></template
              ></NDataTable
            ></NTabPane
          >
          <NTabPane name="signals" tab="策略信号"
            ><div class="table-heading">
              <span>{{
                signals
                  ? `计算时间 ${signals.as_of.replace("T", " ")}`
                  : "尚未计算"
              }}</span
              ><NButton :loading="analyzing" @click="analyze"
                ><template #icon><RefreshCw :size="16" /></template
                >{{ analyzing ? "计算中" : "刷新策略" }}</NButton
              >
            </div>
            <NAlert
              v-if="signals?.stale"
              type="warning"
              style="margin-bottom: 12px"
              >账本或交易日已变化，当前信号已过期</NAlert
            ><template v-if="signals && !signals.stale"
              ><NAlert
                v-for="error in signals.errors"
                :key="error"
                type="warning"
                style="margin-bottom: 12px"
                >{{ error }}</NAlert
              >
              <div v-if="signals.rsi" class="rsi-summary">
                <b>512890 · 周线 RSI6</b
                ><span>RSI {{ signals.rsi.rsi.toFixed(2) }}</span
                ><span>目标 {{ signals.rsi.target_layers }} 层</span
                ><span>{{
                  { BUY: "买入", SELL: "卖出", HOLD: "维持", FROZEN: "本周暂停买入" }[
                    signals.rsi.action
                  ] || signals.rsi.action
                }}</span>
              </div>
              <NDataTable
                v-if="signals.grid"
                :columns="signalColumns"
                :data="signals.grid.decisions"
                :scroll-x="850"
                :bordered="false"
              /><NAlert
                v-for="warning in signals.grid?.warnings || []"
                :key="warning"
                type="warning"
                style="margin-top: 12px"
                >{{ warning }}</NAlert
              ></template
            ><NEmpty
              v-else-if="!signals"
              description="暂无策略结果"
              style="padding-block: 48px"
          /></NTabPane>
        </NTabs>
      </template>
      <NEmpty
        v-else-if="!loading && !pageError"
        description="现有账本待接入"
        style="padding: 100px 0"
      />
    </NSpin>
    <TradeEntry
      v-model:show="tradeOpen"
      :account="account"
      :transaction="editing"
      :instrument-id="selectedInstrument"
      @saved="load"
    />
    <NModal
      v-model:show="cashOpen"
      preset="card"
      title="资金记录"
      style="width: min(500px, calc(100vw - 28px))"
      :mask-closable="!savingCash"
      :close-on-esc="!savingCash"
    >
      <form class="journal-form" @submit.prevent="saveCash">
        <div class="form-pair">
          <label
            >变动类型<select v-model="cashForm.kind" :disabled="savingCash">
              <option
                v-for="(label, kind) in kindNames"
                :key="kind"
                :value="kind"
              >
                {{ label }}
              </option>
            </select></label
          ><label
            >记账日期<input
              v-model="cashForm.event_date"
              type="date"
              :min="account?.opening_date"
              :max="today()"
              required
              :disabled="savingCash"
          /></label>
        </div>
        <label v-if="['dividend', 'shares'].includes(cashForm.kind)"
          >关联证券<select
            v-model="cashForm.instrument_id"
            required
            :disabled="savingCash"
          >
            <option value="" disabled>请选择证券</option>
            <option
              v-for="holding in account?.holdings"
              :key="holding.instrument_id"
              :value="holding.instrument_id"
            >
              {{ holding.code.slice(2) }} {{ holding.name }}
            </option>
          </select></label
        ><label v-if="cashForm.kind === 'shares'"
          >股数变动<input
            v-model="cashForm.quantity"
            type="number"
            step="1"
            required
            :disabled="savingCash" /></label
        ><label v-else
          >实际金额（元）<input
            v-model="cashForm.amount"
            type="number"
            min="0.01"
            step="0.01"
            required
            :disabled="savingCash" /></label
        ><label
          >备注<input
            v-model="cashForm.note"
            maxlength="1000"
            :disabled="savingCash" /></label
        ><NAlert v-if="cashError" type="error" role="alert">{{
          cashError
        }}</NAlert>
        <div class="form-actions">
          <NButton :disabled="savingCash" @click="cashOpen = false"
            ><template #icon><X :size="16" /></template>取消</NButton
          ><NButton type="primary" attr-type="submit" :loading="savingCash"
            ><template #icon><Check :size="16" /></template>保存记录</NButton
          >
        </div>
      </form>
    </NModal>
  </main>
</template>

<style scoped>
.strategy-page {
  max-width: 1440px;
  margin: 0 auto;
  color: #edf0ef;
}
.strategy-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 20px;
  padding: 8px 0 24px;
}
.section-label {
  color: #98a2a5;
  font-size: 11px;
  margin: 0 0 7px;
}
h1 {
  font-size: 24px;
  line-height: 1.4;
  font-weight: 600;
  margin: 0 0 7px;
}
.account-meta,
.page-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.account-meta {
  font-size: 12px;
  color: #a8b0b2;
}
.account-meta span + span {
  padding-left: 12px;
  border-left: 1px solid #41474b;
}
.account-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: 24px 0;
  border-top: 1px solid #363d40;
  gap: 20px;
}
.account-metrics > div {
  display: grid;
  gap: 6px;
}
.account-metrics span,
.account-metrics small {
  font-size: 12px;
  color: #a0aaad;
}
.account-metrics strong {
  font-size: 28px;
  line-height: 1.4;
  font-weight: 550;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.cash-value {
  color: #63e2b7;
}
.allocation-band {
  padding-bottom: 24px;
}
.allocation-track {
  width: 100%;
  height: 10px;
  display: flex;
  background: #353d40;
  gap: 3px;
  overflow: hidden;
}
.allocation-track span {
  min-width: 0;
  flex-shrink: 1;
}
.allocation-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 24px;
  margin-top: 12px;
  font-size: 12px;
  color: #abb4b7;
}
.allocation-legend span {
  display: flex;
  gap: 6px;
  align-items: center;
}
.allocation-legend b {
  font-weight: 500;
  color: #e1e6e4;
  font-variant-numeric: tabular-nums;
}
.allocation-legend i {
  width: 7px;
  height: 7px;
  display: inline-block;
}
.limit-band {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  padding: 16px 0;
  border-block: 1px solid #363d40;
}
.strategy-config-title {
  margin: 18px 0 0;
  color: #e1e6e4;
  font-size: 13px;
  font-weight: 600;
}
.limit-band div,
.limit-field {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.limit-field input {
  width: 88px;
  height: 32px;
  padding: 0 8px;
  border: 1px solid #4a5558;
  border-radius: 6px;
  background: #23282a;
  color: #e1e6e4;
  font: inherit;
  font-variant-numeric: tabular-nums;
}
.limit-error {
  margin: 8px 0 0;
  color: #e88080;
  font-size: 12px;
}
.groups-band {
  display: grid;
  gap: 10px;
  margin-top: 4px;
  padding: 14px 16px;
  border: 1px solid #363d40;
  border-radius: 10px;
  background: #1c2123;
}
.share-row,
.group-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.share-row span,
.group-row span {
  font-size: 12px;
  color: #a0aaad;
}
.share-row input,
.group-row input {
  width: 68px;
  height: 30px;
  padding: 0 8px;
  border: 1px solid #4a5558;
  border-radius: 6px;
  background: #23282a;
  color: #e1e6e4;
  font: inherit;
  font-variant-numeric: tabular-nums;
}
.group-row .group-name {
  width: 88px;
}
.group-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.limit-band span {
  font-size: 12px;
  color: #a0aaad;
}
.limit-band b {
  font-size: 14px;
  font-weight: 500;
}
.journal-tabs {
  margin-top: 18px;
}
.table-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  min-height: 42px;
  margin-bottom: 8px;
  font-size: 12px;
  color: #a0aaad;
}
.list-toggle {
  display: flex;
  gap: 7px;
  align-items: center;
}
.list-toggle input {
  accent-color: #63e2b7;
}
:deep(.security-code) {
  color: #969fa3;
  font-size: 11px;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
:deep(.security-name) {
  font-weight: 500;
}
:deep(.n-data-table-td) {
  font-variant-numeric: tabular-nums;
}
:deep(.row-tools) {
  display: flex;
  gap: 2px;
}
.rsi-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  padding: 18px 0;
  border-bottom: 1px solid #363d40;
  margin-bottom: 16px;
}
@media (max-width: 760px) {
  .strategy-heading {
    align-items: flex-start;
    flex-direction: column;
    gap: 16px;
  }
  .page-actions {
    gap: 8px;
    width: 100%;
  }
  .page-actions > :last-child {
    margin-left: auto;
  }
  .account-metrics {
    gap: 20px 12px;
    grid-template-columns: 1fr 1fr;
  }
  .account-metrics > div:first-child {
    grid-column: 1 / -1;
  }
  .account-metrics strong {
    font-size: 22px;
  }
  .account-metrics > div:first-child strong {
    font-size: 28px;
  }
  .allocation-legend {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }
  .allocation-legend span {
    gap: 5px;
    font-size: 11px;
  }
  .limit-band {
    grid-template-columns: 1fr 1fr;
    gap: 14px;
  }
  .limit-band div {
    display: grid;
    gap: 4px;
  }
  .table-heading {
    align-items: flex-start;
  }
}
</style>
