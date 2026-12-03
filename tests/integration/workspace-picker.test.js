import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import WorkspaceSetup from '../../src/components/layout/WorkspaceSetup.vue'

const { openWorkspace, push } = vi.hoisted(() => ({ openWorkspace: vi.fn(), push: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('../../src/store', () => ({ useAppStore: () => ({
  recentWorkspaces: [], config: { defaultWorkspacePath: '/work' },
  loadConfig: vi.fn(), logEvent: vi.fn(), loadRecents: vi.fn(), openWorkspace,
}) }))
afterEach(() => { vi.unstubAllGlobals(); vi.resetAllMocks() })

it('keeps workspace choices and shows the failure in the dialog until creation succeeds', async () => {
  vi.stubGlobal('canonic', { config: { exists: async () => true } })
  openWorkspace.mockRejectedValueOnce('Permission denied').mockResolvedValueOnce(undefined)
  const wrapper = mount(WorkspaceSetup, { global: { stubs: { SettingsModal: true, SetupScreen: true } } })
  try {
    await flushPromises()
    await wrapper.get('.action-btn').trigger('click')
    await wrapper.get('.modal input').setValue('notes')
    await wrapper.get('.modal .btn-primary').trigger('click')
    await flushPromises()
    expect(wrapper.find('.modal').exists()).toBe(true)
    expect(wrapper.get('.modal [role="alert"]').text()).toContain('Permission denied')
    expect(wrapper.get('.modal input').element.value).toBe('notes')
    expect(push).not.toHaveBeenCalled()
    await wrapper.get('.modal .btn-primary').trigger('click')
    await flushPromises()
    expect(openWorkspace).toHaveBeenLastCalledWith('/work/notes', 'pm-framework')
    expect(push).toHaveBeenCalledWith('/workspace')
    expect(wrapper.find('.modal').exists()).toBe(false)
  } finally { wrapper.unmount() }
})
