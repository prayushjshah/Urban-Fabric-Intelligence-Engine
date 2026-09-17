import { disclosureStore } from '@/state/disclosure';

/** Signed-in user. Mocked until the gateway's OIDC session exists. */
export const currentUser = {
  id: 'usr-demo',
  name: 'Asha Rao',
  email: 'asha@studio.example',
  organisation: 'Rao Urban Studio',
  initials: 'AR',
} as const;

disclosureStore.getState().load(currentUser.id);
