import { reactive } from 'vue';

import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import { t } from '@/language/index';

export const useTableFields = () => {
  const tableSettings = reactive({
    fields: [
      {
        name: t('用户名'),
        field: 'username',
        data_type: CUSTOM_FIELD_DATA_TYPE.STRING,
        options: [],
        disabled: true,
      },
      {
        name: t('姓名'),
        field: 'full_name',
        data_type: CUSTOM_FIELD_DATA_TYPE.STRING,
        options: [],
      },
      {
        name: t('手机号'),
        field: 'phone',
        data_type: CUSTOM_FIELD_DATA_TYPE.NUMBER,
        options: [],
      },
      {
        name: t('邮箱'),
        field: 'email',
        data_type: CUSTOM_FIELD_DATA_TYPE.STRING,
        options: [],
      },
      {
        name: t('所属组织'),
        field: 'departments',
        data_type: CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM,
        options: [],
      },
    ],
    checked: ['username', 'full_name', 'phone', 'email', 'departments'],
    size: 'small',
    trigger: 'click',
  });

  const handleSettingChange = ({ checked, size }) => {
    tableSettings.checked = checked;
    tableSettings.size = size;
  };

  return {
    tableSettings,
    handleSettingChange,
  };
};
