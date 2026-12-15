<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div class="card budget-card">
      <div class="budget-row">
        <label for="budget-slider" class="budget-label">{{ t('restocking.budget') }}</label>
        <span class="budget-value">{{ formatCurrency(budget, currentCurrency) }}</span>
      </div>
      <input
        id="budget-slider"
        v-model.number="budget"
        type="range"
        class="budget-slider"
        :min="BUDGET_MIN"
        :max="BUDGET_MAX"
        :step="BUDGET_STEP"
        :style="{ '--fill': sliderFill }"
      />
      <div class="budget-scale">
        <span>{{ formatCurrency(BUDGET_MIN, currentCurrency) }}</span>
        <span>{{ formatCurrency(BUDGET_MAX, currentCurrency) }}</span>
      </div>
    </div>

    <div v-if="error" class="error">{{ error }}</div>

    <template v-else-if="recommendation">
      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.plannedSpend') }}</div>
          <div class="stat-value">{{ formatCurrency(recommendation.total_cost, currentCurrency) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ formatCurrency(recommendation.remaining_budget, currentCurrency) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.itemsSelected') }}</div>
          <div class="stat-value">{{ recommendation.items.length }}</div>
        </div>
      </div>

      <div class="card" :class="{ stale: loading }">
        <div class="card-header">
          <div>
            <h3 class="card-title">{{ t('restocking.recommended') }}</h3>
            <p class="card-hint">{{ t('restocking.recommendedHint') }}</p>
          </div>
          <button
            class="place-order-btn"
            :disabled="!canPlaceOrder"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="submittedOrder" class="notice success">
          <span>
            {{ t('restocking.orderPlaced', {
              number: submittedOrder.order_number,
              date: formatDate(submittedOrder.expected_delivery)
            }) }}
          </span>
          <router-link to="/orders" class="notice-link">{{ t('restocking.viewOrders') }}</router-link>
        </div>
        <div v-if="submitError" class="notice danger">{{ submitError }}</div>

        <div v-if="recommendation.items.length === 0" class="empty">
          {{ t('restocking.noItems') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in recommendation.items" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td><span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span></td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ formatCurrencyWithDecimals(item.unit_cost, currentCurrency, 2) }}</td>
                <td class="num"><strong>{{ formatCurrency(item.line_total, currentCurrency) }}</strong></td>
                <td class="num">{{ t('orders.submitted.leadTimeDays', { days: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
          <p class="lead-time-note">{{ t('restocking.longestLeadTime', { days: longestLeadTime }) }}</p>
        </div>
      </div>

      <div v-if="recommendation.skipped.length" class="card skipped-card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.skipped') }} ({{ recommendation.skipped.length }})</h3>
        </div>
        <div class="table-container">
          <table>
            <tbody>
              <tr v-for="item in recommendation.skipped" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td><span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span></td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ formatCurrency(item.line_total, currentCurrency) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <div v-else class="loading">{{ t('common.loading') }}</div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

// Slider bounds in USD. Ordering every forecast item costs about $80K, so
// $100K leaves headroom to show the "everything fits" case.
const BUDGET_MIN = 0
const BUDGET_MAX = 100000
const BUDGET_STEP = 1000
const DEFAULT_BUDGET = 25000
const FETCH_DEBOUNCE_MS = 250

export default {
  name: 'Restocking',
  setup() {
    const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

    const budget = ref(DEFAULT_BUDGET)
    const recommendation = ref(null)
    const loading = ref(false)
    const error = ref(null)
    const submitting = ref(false)
    const submittedOrder = ref(null)
    const submitError = ref(null)

    // Each fetch gets an id; only the newest response is applied, so a slow
    // reply for an old slider position can't overwrite a newer one.
    let latestRequestId = 0
    let debounceTimer = null

    const loadRecommendation = async () => {
      const requestId = ++latestRequestId
      try {
        loading.value = true
        error.value = null
        const data = await api.getRestockRecommendations(budget.value)
        if (requestId === latestRequestId) {
          recommendation.value = data
        }
      } catch (err) {
        if (requestId === latestRequestId) {
          error.value = 'Failed to load recommendations: ' + err.message
          console.error('Restocking load error:', err)
        }
      } finally {
        if (requestId === latestRequestId) {
          loading.value = false
        }
      }
    }

    watch(budget, () => {
      submittedOrder.value = null
      submitError.value = null
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(loadRecommendation, FETCH_DEBOUNCE_MS)
    })

    onMounted(loadRecommendation)
    onBeforeUnmount(() => clearTimeout(debounceTimer))

    const sliderFill = computed(() => {
      const pct = ((budget.value - BUDGET_MIN) / (BUDGET_MAX - BUDGET_MIN)) * 100
      return `${pct}%`
    })

    const longestLeadTime = computed(() => {
      const items = recommendation.value?.items || []
      return items.length ? Math.max(...items.map(item => item.lead_time_days)) : 0
    })

    // Disabled while a fetch is pending so the order always matches the
    // recommendation on screen (the server recomputes from the same budget).
    const canPlaceOrder = computed(() => {
      return !submitting.value &&
        !loading.value &&
        recommendation.value?.budget === budget.value &&
        recommendation.value.items.length > 0
    })

    const placeOrder = async () => {
      if (!canPlaceOrder.value) return
      try {
        submitting.value = true
        submitError.value = null
        submittedOrder.value = await api.createRestockOrder(budget.value)
      } catch (err) {
        const detail = err.response?.data?.detail
        submitError.value = `${t('restocking.orderFailed')}: ${detail || err.message}`
        console.error('Place order error:', err)
      } finally {
        submitting.value = false
      }
    }

    // API dates are plain YYYY-MM-DD. Parse them as local dates, because
    // new Date('YYYY-MM-DD') is read as UTC and shows the previous day in US
    // time zones.
    const formatDate = (dateString) => {
      const [year, month, day] = dateString.split('-').map(Number)
      const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
      return new Date(year, month - 1, day).toLocaleDateString(locale, {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      })
    }

    return {
      t,
      currentCurrency,
      translateProductName,
      formatCurrency,
      formatCurrencyWithDecimals,
      formatDate,
      BUDGET_MIN,
      BUDGET_MAX,
      BUDGET_STEP,
      budget,
      sliderFill,
      recommendation,
      loading,
      error,
      submitting,
      submittedOrder,
      submitError,
      longestLeadTime,
      canPlaceOrder,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.5rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 1rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.budget-value {
  font-size: 2rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 8px;
  border-radius: 999px;
  background: linear-gradient(to right, #2563eb 0%, #2563eb var(--fill), #e2e8f0 var(--fill), #e2e8f0 100%);
  outline: none;
  cursor: pointer;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #fff;
  border: 3px solid #2563eb;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.2);
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  border: 3px solid #2563eb;
}

.budget-slider:focus-visible::-webkit-slider-thumb {
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.25);
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.75rem;
  color: #64748b;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 1rem;
}

.card-hint {
  margin: 0.25rem 0 0;
  font-size: 0.813rem;
  color: #64748b;
}

.stale {
  opacity: 0.6;
  transition: opacity 0.15s;
}

.place-order-btn {
  flex-shrink: 0;
  padding: 0.625rem 1.25rem;
  border: none;
  border-radius: 8px;
  background: #0f172a;
  color: #fff;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.notice {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  border-radius: 8px;
  font-size: 0.875rem;
}

.notice.success {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
}

.notice.danger {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.notice-link {
  color: #166534;
  font-weight: 600;
  white-space: nowrap;
}

.num {
  text-align: right;
}

.empty {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.lead-time-note {
  margin: 0.75rem 0 0;
  font-size: 0.813rem;
  color: #64748b;
  text-align: right;
}

.skipped-card {
  color: #64748b;
}

.skipped-card strong {
  color: #64748b;
}
</style>
