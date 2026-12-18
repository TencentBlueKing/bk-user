import { defineStore } from 'pinia';

import { getFields } from '@/http/settingFiles';
import type { TenantSettingFieldItem } from '@/http/types/settingFiles';

export const useFieldData = defineStore('useFieldData', {
  state: () => ({
    data: [] as TenantSettingFieldItem[],
    isPreviewLoading: false,
  }),
  actions: {
    async initFieldsData() {
      const res = await getFields();
      const builtinFields = res.data?.builtin_fields || [];
      const customFields = res.data?.custom_fields || [];
      this.data = [...builtinFields, ...customFields];
    },
  },
});
