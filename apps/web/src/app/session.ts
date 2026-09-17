import { disclosureStore } from '@/state/disclosure';
import { currentUser } from './identity';

export { currentUser };

disclosureStore.getState().load(currentUser.id);
