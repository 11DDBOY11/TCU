import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

test.describe('TCU Pharmacy Ops E2E & Accessibility', () => {
  test('canonical scenarios and zero serious/critical axe violations across all tabs', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByText('Last-Mile Pharmacy Decision Support')).toBeVisible();

    const tabs = [
      'Network Risk Dashboard',
      'Shortage Detail & Replay',
      'Transfer & Procurement Review',
      'Policy Replay, Backtest & Audit',
    ];

    for (const tabName of tabs) {
      await page.getByRole('tab', { name: tabName }).click();
      await expect(page.getByRole('tabpanel')).toBeVisible();
      const results = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
        .analyze();
      const seriousOrCritical = results.violations.filter(
        (v) => v.impact === 'serious' || v.impact === 'critical'
      );
      expect(seriousOrCritical, `Axe violations on ${tabName}`).toEqual([]);
    }
  });
});
