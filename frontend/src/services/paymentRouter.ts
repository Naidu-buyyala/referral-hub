import { Capacitor } from "@capacitor/core";
import { NativePurchases, PURCHASE_TYPE } from "@capgo/native-purchases";
import type { CreateOrderResponse, ReferralRequestOut } from "../types/job";

export type RuntimePlatform = "web" | "android" | "ios";
export const APPLE_STANDARD_PRODUCT_ID = "com.referhub.referral.standard";

type AuthFetchFn = (path: string, init?: RequestInit) => Promise<Response>;

export function detectRuntimePlatform(): RuntimePlatform {
  const platform = Capacitor.getPlatform();
  if (platform === "ios") return "ios";
  if (platform === "android") return "android";
  return "web";
}

export async function payWithWalletCredit(
  authFetch: AuthFetchFn,
  params: {
    referralRequestId?: string;
    jobId?: string;
    candidatePitch?: string;
    endorsementPitch?: string;
    resumeUrl?: string;
  }
): Promise<ReferralRequestOut> {
  const res = await authFetch("/api/v1/referrals/pay-with-wallet", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      referral_request_id: params.referralRequestId ?? null,
      job_id: params.jobId ?? null,
      candidate_pitch: params.candidatePitch ?? null,
      endorsement_pitch: params.endorsementPitch ?? null,
      resume_url: params.resumeUrl ?? null,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.detail || "Wallet credit payment failed");
  }
  return data as ReferralRequestOut;
}

export async function confirmRazorpayOrSandboxPayment(
  authFetch: AuthFetchFn,
  order: CreateOrderResponse,
  options?: { simulateFailure?: boolean }
): Promise<ReferralRequestOut> {
  const simulateFailure = Boolean(options?.simulateFailure);

  if (order.gateway === "razorpay" && order.razorpay_key_id && !simulateFailure) {
    // Load Razorpay Checkout script if running on Web or Android WebView
    const rzpWindow = window as unknown as {
      Razorpay?: new (opts: Record<string, unknown>) => { open: () => void };
    };
    if (rzpWindow.Razorpay) {
      return new Promise<ReferralRequestOut>((resolve, reject) => {
        const instance = new rzpWindow.Razorpay!({
          key: order.razorpay_key_id,
          amount: order.amount_inr * 100,
          currency: order.currency,
          name: "ReferHub",
          description: `Verified Referral — ${order.company_name}`,
          order_id: order.gateway_order_id,
          handler: async (resp: {
            razorpay_payment_id: string;
            razorpay_signature: string;
          }) => {
            try {
              const confirmRes = await authFetch("/api/v1/referrals/confirm-payment", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  referral_request_id: order.referral_request_id,
                  gateway_order_id: order.gateway_order_id,
                  gateway_payment_id: resp.razorpay_payment_id,
                  gateway_signature: resp.razorpay_signature,
                  simulate_failure: false,
                }),
              });
              const data = await confirmRes.json().catch(() => ({}));
              if (!confirmRes.ok) {
                reject(new Error(data?.detail || "Razorpay confirmation failed"));
                return;
              }
              resolve(data as ReferralRequestOut);
            } catch (err) {
              reject(err);
            }
          },
          modal: {
            ondismiss: () => reject(new Error("Payment checkout was dismissed")),
          },
          theme: { color: "#4F46E5" },
        });
        instance.open();
      });
    }
  }

  const res = await authFetch("/api/v1/referrals/confirm-payment", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      referral_request_id: order.referral_request_id,
      gateway_order_id: order.gateway_order_id,
      simulate_failure: simulateFailure,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.detail || "Payment confirmation failed");
  }
  return data as ReferralRequestOut;
}

export async function confirmAppleInAppPurchase(
  authFetch: AuthFetchFn,
  referralRequestId: string,
  options?: { simulateNativeSheet?: boolean }
): Promise<ReferralRequestOut> {
  const platform = detectRuntimePlatform();
  let txId = `sandbox_tx_${Date.now()}`;
  let jwsRep = `dev_sandbox_jws_${txId}`;
  const productId = APPLE_STANDARD_PRODUCT_ID;

  if (platform === "ios" && !options?.simulateNativeSheet) {
    const purchase = await NativePurchases.purchaseProduct({
      productIdentifier: productId,
      productType: PURCHASE_TYPE.INAPP,
      quantity: 1,
    });
    const raw = purchase as unknown as Record<string, unknown>;
    txId = String(raw.transactionId || raw.id || txId);
    jwsRep = String(raw.jwsRepresentation || raw.receipt || jwsRep);
  }

  const res = await authFetch("/api/v1/referrals/confirm-apple-iap", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      referral_request_id: referralRequestId,
      product_id: productId,
      transaction_id: txId,
      jws_representation: jwsRep,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.detail || "Apple IAP receipt verification failed");
  }
  return data as ReferralRequestOut;
}
