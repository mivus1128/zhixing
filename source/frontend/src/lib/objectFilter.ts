import type { TradeObject } from '../api/types'

export type ObjectCategoryFilter = '全部' | string

export interface ObjectFilterState {
  category: ObjectCategoryFilter
  assetType: string
  market: string
  keyword: string
}

export interface ObjectCategoryOption {
  value: ObjectCategoryFilter
  label: string
  count: number
}

export const defaultObjectFilter: ObjectFilterState = {
  category: '全部',
  assetType: '全部',
  market: '全部',
  keyword: '',
}

const categoryOrder = ['交易标的', '行情对象', '宏观对象'] as const
const assetTypeOrder = ['ETF', '股票', '指数', '外汇', '大宗商品', '股指期货'] as const
const marketOrder = ['SH', 'SZ', 'MACRO'] as const

function categoryRank(kind: string): number {
  const index = categoryOrder.indexOf(kind as (typeof categoryOrder)[number])
  return index >= 0 ? index : categoryOrder.length
}

function orderByPreference(values: Iterable<string>, preferred: readonly string[]): string[] {
  const unique = [...new Set(values)]
  return unique.sort((left, right) => {
    const leftIndex = preferred.indexOf(left)
    const rightIndex = preferred.indexOf(right)
    if (leftIndex >= 0 && rightIndex >= 0) {
      return leftIndex - rightIndex
    }
    if (leftIndex >= 0) {
      return -1
    }
    if (rightIndex >= 0) {
      return 1
    }
    return left.localeCompare(right, 'zh-Hans-CN')
  })
}

export function isBackgroundObject(object: Pick<TradeObject, '类型'>): boolean {
  return object.类型 !== '交易标的'
}

export function sortObjectsByCategory(
  objects: readonly TradeObject[],
): TradeObject[] {
  return [...objects].sort(
    (left, right) => categoryRank(left.类型) - categoryRank(right.类型),
  )
}

export function buildCategoryOptions(
  objects: readonly TradeObject[],
): ObjectCategoryOption[] {
  const counts = new Map<string, number>()
  for (const object of objects) {
    counts.set(object.类型, (counts.get(object.类型) ?? 0) + 1)
  }

  const orderedKinds = orderByPreference(
    [...categoryOrder, ...counts.keys()],
    categoryOrder,
  )

  return [
    { value: '全部', label: '全部', count: objects.length },
    ...orderedKinds.map((kind) => ({
      value: kind,
      label: kind,
      count: counts.get(kind) ?? 0,
    })),
  ]
}

export function collectAssetTypeOptions(objects: readonly TradeObject[]): string[] {
  return orderByPreference(
    objects.map((object) => object.资产类型),
    assetTypeOrder,
  )
}

export function collectMarketOptions(objects: readonly TradeObject[]): string[] {
  return orderByPreference(
    objects.map((object) => object.market),
    marketOrder,
  )
}

export function hasActiveObjectFilter(filter: ObjectFilterState): boolean {
  return (
    filter.category !== '全部' ||
    filter.assetType !== '全部' ||
    filter.market !== '全部' ||
    filter.keyword.trim().length > 0
  )
}

export function matchesObjectFilter(
  object: Pick<TradeObject, 'object_id' | 'market' | 'symbol' | '名称' | '类型' | '资产类型'>,
  filter: ObjectFilterState,
): boolean {
  if (filter.category !== '全部' && object.类型 !== filter.category) {
    return false
  }
  if (filter.assetType !== '全部' && object.资产类型 !== filter.assetType) {
    return false
  }
  if (filter.market !== '全部' && object.market !== filter.market) {
    return false
  }

  const query = filter.keyword.trim().toLowerCase()
  if (query.length > 0) {
    const haystack = `${object.object_id} ${object.symbol} ${object.名称} ${object.类型} ${object.资产类型}`.toLowerCase()
    if (!haystack.includes(query)) {
      return false
    }
  }

  return true
}

export function filterTradeObjects(
  objects: readonly TradeObject[],
  filter: ObjectFilterState,
): TradeObject[] {
  return sortObjectsByCategory(objects).filter((object) =>
    matchesObjectFilter(object, filter),
  )
}
