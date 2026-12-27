export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export const ALL_DIETS: DietType[] = ["veg", "jain", "eggetarian", "nonveg"];

export const SUPPORTED_ALLERGENS = [
  "dairy",
  "gluten",
  "soy",
  "peanut",
  "tree_nut",
  "egg",
  "shellfish",
] as const;

export interface UserProfile {
  diet: DietType;
  allergens: string[];
  city: string | null;
  default_budget: string | null;
}

export interface UserMe {
  id: string;
  email: string;
  name: string;
  is_active: boolean;
  profile: UserProfile;
}

export interface UserAddress {
  id: string;
  label: string;
  address_line: string;
  city: string;
  postal_code: string | null;
  lat: number;
  lng: number;
  is_default: boolean;
}

export interface CartRestaurantInfo {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  is_open: boolean;
  is_currently_open: boolean;
  open_hours: string;
}

export interface CartItem {
  id: string;
  dish_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price: string;
  quantity: number;
  line_total: string;
}

export interface Cart {
  id: string;
  version: number;
  restaurant: CartRestaurantInfo | null;
  items: CartItem[];
  item_count: number;
  subtotal: string;
}

export interface OrderPreview {
  confirmation_id: string | null;
  high_value_challenge_id: string | null;
  cart_version: number;
  restaurant: {
    id: string;
    name: string;
    city: string;
    cuisine: string;
    open_hours: string;
    is_currently_open: boolean;
  };
  items: Array<{
    dish_id: string;
    dish_name: string;
    quantity: number;
    unit_price: string;
    line_total: string;
  }>;
  subtotal: string;
  delivery_fee: string;
  tax: string;
  total_amount: string;
  delivery_address: {
    id: string;
    label: string;
    address_line: string;
    city: string;
    postal_code: string | null;
    lat: number;
    lng: number;
  };
  estimated_eta_minutes: number;
  estimated_distance_km: number;
  eta_note: string;
  expires_at: string | null;
  requires_high_value_confirmation: boolean;
  high_value_confirmed: boolean;
  high_value_threshold: string;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface Order {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  status: OrderStatus;
  subtotal: string;
  delivery_fee: string;
  tax: string;
  total_amount: string;
  eta_minutes: number;
  eta_note: string;
  delivery_address_snapshot: Record<string, unknown>;
  items: Array<{
    id: string;
    dish_id: string;
    dish_name_snapshot: string;
    unit_price: string;
    quantity: number;
    line_total: string;
  }>;
  cancel_reason: string | null;
  placed_at: string;
  cancelled_at: string | null;
  updated_at: string;
}

export interface ToolActivity {
  name: string;
  arguments: Record<string, unknown>;
  status: "running" | "ok" | "error";
  result?: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  tools: ToolActivity[];
  error?: string;
}

export interface SSEEvent {
  event: "tool_call" | "tool_result" | "delta" | "done" | "error";
  data: Record<string, unknown>;
}
