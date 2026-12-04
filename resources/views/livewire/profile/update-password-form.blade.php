<?php

use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Hash;
use Illuminate\Validation\Rules\Password;
use Illuminate\Validation\ValidationException;
use Livewire\Volt\Component;

new class extends Component
{
    public string $current_password = '';
    public string $password = '';
    public string $password_confirmation = '';
    public bool $passwordUpdated = false;

    /**
     * Update the password for the currently authenticated user.
     */
    public function updatePassword(): void
    {
        $this->passwordUpdated = false;

        try {
            $validated = $this->validate([
                'current_password' => ['required', 'string', 'current_password'],
                'password' => ['required', 'string', Password::defaults(), 'confirmed'],
            ], [
                'current_password.current_password' => __('Current password is incorrect.'),
                'password.confirmed' => __('Password confirmation does not match.'),
            ]);
        } catch (ValidationException $e) {
            $this->reset('current_password', 'password', 'password_confirmation');

            $this->dispatch('toast', type: 'error', message: $e->validator->errors()->first());

            throw $e;
        }

        try {
            $saved = Auth::user()->update([
                'password' => Hash::make($validated['password']),
            ]);
        } catch (\Throwable $e) {
            report($e);

            $saved = false;
        } finally {
            $this->reset('current_password', 'password', 'password_confirmation');
        }

        if (! $saved) {
            $message = __('Unable to confirm the password change. Please try again.');

            $this->addError('password', $message);
            $this->dispatch('toast', type: 'error', message: $message);

            return;
        }

        $this->passwordUpdated = true;
        $this->dispatch('password-updated');
        $this->dispatch('toast', type: 'success', message: __('Password changed successfully.'));
    }
}; ?>

<section>
    <header>
        <h2 class="text-lg font-medium text-gray-900">
            {{ __('Update Password') }}
        </h2>

        <p class="mt-1 text-sm text-gray-600">
            {{ __('Ensure your account is using a long, random password to stay secure.') }}
        </p>
    </header>

    <form wire:submit="updatePassword" class="mt-6 space-y-6">
        <div>
            <x-input-label for="update_password_current_password" :value="__('Current Password')" />
            <x-text-input wire:model="current_password" id="update_password_current_password" name="current_password" type="password" class="mt-1 block w-full" autocomplete="current-password" />
            <x-input-error :messages="$errors->get('current_password')" class="mt-2" />
        </div>

        <div>
            <x-input-label for="update_password_password" :value="__('New Password')" />
            <x-text-input wire:model="password" id="update_password_password" name="password" type="password" class="mt-1 block w-full" autocomplete="new-password" />
            <x-input-error :messages="$errors->get('password')" class="mt-2" />
        </div>

        <div>
            <x-input-label for="update_password_password_confirmation" :value="__('Confirm Password')" />
            <x-text-input wire:model="password_confirmation" id="update_password_password_confirmation" name="password_confirmation" type="password" class="mt-1 block w-full" autocomplete="new-password" />
            <x-input-error :messages="$errors->get('password_confirmation')" class="mt-2" />
        </div>

        <div class="flex items-center gap-4">
            <x-primary-button wire:loading.attr="disabled" wire:target="updatePassword">
                <span wire:loading.remove wire:target="updatePassword">{{ __('Save') }}</span>
                <span wire:loading wire:target="updatePassword">{{ __('Saving...') }}</span>
            </x-primary-button>

            @if ($passwordUpdated)
                <p role="status" class="text-sm font-medium text-green-600">
                    {{ __('Password changed successfully.') }}
                </p>
            @endif
        </div>
    </form>
</section>
