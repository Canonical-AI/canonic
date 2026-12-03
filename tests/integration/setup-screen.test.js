import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SetupScreen from '../../src/components/layout/SetupScreen.vue'

const { saveConfig } = vi.hoisted(() => ({ saveConfig: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('../../src/store', () => ({ useAppStore: () => ({ saveConfig }) }))

const bridge = {
  config: { read: vi.fn().mockResolvedValue(null) },
  workspace: { getDefault: vi.fn().mockResolvedValue('/Users/test/canonic') },
}

function mountScreen() {
  vi.stubGlobal('canonic', bridge)
  return mount(SetupScreen)
}

// Walk the four onboarding steps without saving, leaving the final "Get started" button ready.
async function advanceToFinalStep(wrapper) {
  await wrapper.findAll('.field-input')[0].setValue('Jane')
  for (let i = 0; i < 3; i++) {
    await wrapper.get('.step .btn-primary').trigger('click')
    await flushPromises()
  }
  expect(wrapper.get('.step-title').text()).toContain('Inline completions')
}

afterEach(() => {
  vi.unstubAllGlobals()
  saveConfig.mockReset()
})

describe('first-run setup save', () => {
  it('recovers from a rejected config write and retries without re-entering the profile', async () => {
    saveConfig
      .mockRejectedValueOnce(new Error('disk is full'))
      .mockResolvedValueOnce({ success: true, config: {} })
    const wrapper = mountScreen()
    try {
      await flushPromises()
      await advanceToFinalStep(wrapper)

      await wrapper.get('.step .btn-primary').trigger('click')
      await flushPromises()

      // The failure is surfaced accessibly and the form stays usable.
      expect(wrapper.get('[role="alert"]').text()).toContain('disk is full')
      const saveButton = wrapper.get('.step .btn-primary')
      expect(saveButton.attributes('disabled')).toBeUndefined()
      expect(saveButton.text()).not.toContain('Saving')
      // Still on the last step: nothing to re-enter.
      expect(wrapper.get('.step-title').text()).toContain('Inline completions')
      expect(wrapper.emitted('done')).toBeUndefined()

      await saveButton.trigger('click')
      await flushPromises()

      expect(saveConfig).toHaveBeenCalledTimes(2)
      const [first, second] = saveConfig.mock.calls.map(([cfg]) => cfg)
      expect(second.displayName).toBe('Jane')
      expect(second.providers).toEqual(first.providers)
      expect(wrapper.emitted('done')).toHaveLength(1)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps the final step and shows an alert when the write reports failure', async () => {
    saveConfig
      .mockResolvedValueOnce({ success: false, errors: ['Could not write config'] })
      .mockResolvedValueOnce({ success: true, config: {} })
    const wrapper = mountScreen()
    try {
      await flushPromises()
      await advanceToFinalStep(wrapper)

      await wrapper.get('.step .btn-primary').trigger('click')
      await flushPromises()

      expect(wrapper.get('[role="alert"]').text()).toContain('Could not write config')
      expect(wrapper.get('.step-title').text()).toContain('Inline completions')
      expect(wrapper.get('.step .btn-primary').attributes('disabled')).toBeUndefined()

      await wrapper.get('.step .btn-primary').trigger('click')
      await flushPromises()
      expect(wrapper.emitted('done')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('still returns to the profile step when the write reports field errors', async () => {
    saveConfig.mockResolvedValueOnce({
      success: false,
      errors: { displayName: 'Display name is required' },
    })
    const wrapper = mountScreen()
    try {
      await flushPromises()
      await advanceToFinalStep(wrapper)

      await wrapper.get('.step .btn-primary').trigger('click')
      await flushPromises()

      expect(wrapper.get('.step-title').text()).toContain('Set up your profile')
      expect(wrapper.get('.field-error').text()).toContain('Display name is required')
      expect(wrapper.emitted('done')).toBeUndefined()
    } finally {
      wrapper.unmount()
    }
  })
})
