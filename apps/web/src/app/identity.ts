import type { Capability } from '@/api/types';

export interface Identity {
  id: string;
  name: string;
  email: string;
  organisation: string;
  initials: string;
  /** Mock mode only: organisation capabilities of this persona. Live mode asks the gateway. */
  mockCapabilities: readonly Capability[];
}

/** The signed-in designer. The local preview signs this identity in with the development sign-in. */
const DESIGNER: Identity = {
  id: 'usr-demo',
  name: 'Asha Rao',
  email: 'asha@studio.example',
  organisation: 'Rao Urban Studio',
  initials: 'AR',
  mockCapabilities: [],
};

/**
 * Mock personas for the validation window (feature 002). Pick one with `?as=<key>`; the choice is
 * remembered for the browser tab. Mock mode only; live mode always uses the signed-in identity.
 */
export const MOCK_PERSONAS: Record<string, Identity> = {
  designer: DESIGNER,
  'validator-a': {
    id: 'usr-meera',
    name: 'Meera Kulkarni',
    email: 'meera@studio.example',
    organisation: 'Rao Urban Studio',
    initials: 'MK',
    mockCapabilities: ['validator', 'data_admin'],
  },
  'validator-b': {
    id: 'usr-rohan',
    name: 'Rohan Desai',
    email: 'rohan@studio.example',
    organisation: 'Rao Urban Studio',
    initials: 'RD',
    mockCapabilities: ['validator'],
  },
  senior: {
    id: 'usr-anita',
    name: 'Anita Shah',
    email: 'anita@studio.example',
    organisation: 'Rao Urban Studio',
    initials: 'AS',
    mockCapabilities: ['validator', 'senior_validator'],
  },
};

const PERSONA_KEY = 'pingala.mockPersona';

function pickPersona(): Identity {
  if (import.meta.env.VITE_API_MODE === 'live') return DESIGNER;
  try {
    const requested = new URLSearchParams(globalThis.location?.search ?? '').get('as');
    if (requested && MOCK_PERSONAS[requested]) {
      globalThis.sessionStorage?.setItem(PERSONA_KEY, requested);
      return MOCK_PERSONAS[requested];
    }
    const remembered = globalThis.sessionStorage?.getItem(PERSONA_KEY);
    if (remembered && MOCK_PERSONAS[remembered]) return MOCK_PERSONAS[remembered];
  } catch {
    // storage unavailable: default persona
  }
  return DESIGNER;
}

export const currentUser: Identity = pickPersona();
