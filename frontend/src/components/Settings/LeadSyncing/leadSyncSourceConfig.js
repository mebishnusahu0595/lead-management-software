import LogoFacebook from '@/components/Icons/FacebookIcon.vue'
import LucideStore from '~icons/lucide/store'
import LucidePhoneIncoming from '~icons/lucide/phone-incoming'

export const supportedSourceTypes = [
  {
    label: 'Facebook',
    value: 'Facebook',
    icon: LogoFacebook,
    info: __(
      'You will need a Meta developer account and an access token to sync leads from Facebook. Read more',
    ),
    link: 'https://www.facebook.com/business/help/503306463479099?id=2190812977867143',
    custom: false,
  },
  {
    label: 'IndiaMART',
    value: 'IndiaMART',
    icon: LucideStore,
    info: __(
      'Paste the Pull API (CRM) key from IndiaMART Seller Panel → Lead Manager → Import/Export Leads → CRM API. IndiaMART allows one sync every 5 minutes, and the key expires if it is not used for 7 days.',
    ),
    link: 'https://help.indiamart.com/knowledge-base/lms-crm-integration-v2',
    custom: false,
  },
  {
    label: 'JustDial',
    value: 'JustDial',
    icon: LucidePhoneIncoming,
    info: __(
      'JustDial sends each lead to your webhook URL. After creating this source, copy the URL below and ask your JustDial account manager to set it up (GET method).',
    ),
    link: '',
    custom: false,
  },
]

export const sourceIcon = {
  Facebook: LogoFacebook,
  IndiaMART: LucideStore,
  JustDial: LucidePhoneIncoming,
}

export const fbSourceFields = [
  {
    name: 'name',
    label: __('Name'),
    type: 'text',
    placeholder: __('Add a name for your source'),
  },
  {
    name: 'access_token',
    label: __('Access Token'),
    type: 'password',
    placeholder: __('Enter your Facebook Access Token'),
  },
]
