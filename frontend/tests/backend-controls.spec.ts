import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { fakeLangGraph } from './langgraph-fixture'

async function modelBackend(page: Page) {
  const fake = await fakeLangGraph(page)
  fake.config.configuration_version = 1
  fake.config.submission_recovery_version = 1
  const entries = [
    ['grok', 'xhigh', null],
    ['grok', 'xhigh', 32000],
    ['deepseek', 'xhigh', null],
    ['grok', 'medium', null],
    ['grok', 'high', null],
    ['grok', 'low', null],
    ['grok', 'medium', 32000],
    ['grok', 'high', 32000],
    ['grok', 'low', 32000],
    ['deepseek', 'medium', null],
    ['deepseek', 'high', null],
    ['deepseek', 'low', null],
  ] as const
  fake.config.catalog = {
    defaults: Object.fromEntries(fake.config.models.map((item) => [item.role, 'grok-xhigh'])),
    models: entries.map(([family, effort, tokens]) => ({
      id: `${family}-${effort}${tokens ? '-32000' : ''}`,
      model: family === 'grok' ? 'grok-4.7' : 'deepseek-v4.1-flash-1017',
      provider: family === 'grok' ? 'openai' : 'openai-responses',
      max_tokens: tokens,
    })),
    efforts: Object.fromEntries(
      entries.map(([family, effort, tokens]) => [
        `${family}-${effort}${tokens ? '-32000' : ''}`,
        effort,
      ]),
    ),
    skills: [],
  }
  return fake
}

test('all role menus omit 32000 variants and order Grok then DeepSeek from low to xhigh', async ({
  page,
}) => {
  const fake = await modelBackend(page)
  const original = structuredClone(fake.config.catalog)
  await page.goto('/')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  const menus = page.getByRole('combobox')
  await expect(menus).toHaveCount(6)
  const expected = [
    'grok-4.7 · low · openai',
    'grok-4.7 · medium · openai',
    'grok-4.7 · high · openai',
    'grok-4.7 · xhigh · openai',
    'deepseek-v4.1-flash-1017 · low · openai-responses',
    'deepseek-v4.1-flash-1017 · medium · openai-responses',
    'deepseek-v4.1-flash-1017 · high · openai-responses',
    'deepseek-v4.1-flash-1017 · xhigh · openai-responses',
  ]
  for (const menu of await menus.all()) {
    await expect(menu.locator('option')).toHaveText(expected)
    await expect(menu).toHaveValue('grok-xhigh')
  }
  expect(fake.config.catalog).toEqual(original)
  const researcher = page.getByRole('combobox', { name: '研究员模型', exact: true })
  await researcher.selectOption('deepseek-low')
  await expect(researcher).toHaveValue('deepseek-low')
  await expect(page.getByRole('combobox', { name: '范围与简报模型' })).toHaveValue('grok-xhigh')
  await expect(page.getByRole('combobox', { name: '最终报告模型' })).toHaveValue('grok-xhigh')
  expect(fake.submissions).toHaveLength(0)
})

test('a 32000 default keeps its selected revision without becoming an available option', async ({
  page,
}) => {
  const fake = await modelBackend(page)
  fake.config.catalog!.defaults.COMPRESSION = 'grok-xhigh-32000'
  await page.goto('/')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  const compression = page.getByRole('combobox', { name: '笔记压缩模型' })
  await expect(compression).toHaveValue('grok-xhigh-32000')
  const current = compression.locator('option[value="grok-xhigh-32000"]')
  await expect(current).toHaveAttribute('hidden', '')
  await expect(current).toHaveText('当前配置 · grok-4.7')
  await expect(compression.locator('option:not([hidden])')).toHaveCount(8)
  await page.getByRole('combobox', { name: '研究员模型', exact: true }).selectOption('grok-low')
  await expect(compression).toHaveValue('grok-xhigh-32000')
  await compression.selectOption('grok-medium')
  await expect(compression).toHaveValue('grok-medium')
  await expect(compression.locator('option[value="grok-xhigh-32000"]')).toHaveCount(0)
  expect(fake.submissions).toHaveLength(0)
})
